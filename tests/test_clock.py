"""Everything that depends on what time it is reads the one clock the database was given, and everybody
is told the days and hours of the casa. How the app shows them is in test_browser_clock.py."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from nheww.config import Settings
from nheww.conversa import StoredConversa
from nheww.db import Database
from nheww.engine import Engine
from nheww.models import Inbound
from nheww.store import Store
from tests.helpers import ANA, FakeFiles, FakeLLM, let_in, say, use
from tests.phones import PASSWORD, Casa, ServedCasa, live, log_in, write

QUESTION = use(("ask_question", {"question": "Onde foi o almoço, Ana?"}))
LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
TODAY = use(("query_ledger", {"sql": "SELECT today()"}))


async def test_a_conversa_happens_at_the_time_of_its_clock(db_path, settings):
    now = datetime(2026, 3, 31, 23, 50, tzinfo=settings.tz)  # already April in UTC
    db = Database(db_path, settings.timezone, clock=lambda: now)
    await db.connect()
    try:
        await db.initialize()
        store, llm = Store(db), FakeLLM()
        engine = Engine(settings, store, llm, StoredConversa(store), FakeFiles())
        await let_in(store, ANA)

        llm.queue(TODAY, say("É dia 31, Ana."))
        await engine.handle(Inbound(ANA.id, key="1", text="que dia é hoje?"))
        assert "Tuesday, 2026-03-31, 23:50 local time" in llm.last_context
        assert llm.tool_results()[0]["rows"] == [["2026-03-31"]]

        # Nine minutes later the subject is still in mind, with the time it began at.
        now += timedelta(minutes=9)
        llm.queue(QUESTION)
        await engine.handle(Inbound(ANA.id, key="2", text="paguei 45 no almoço"))
        assert "an earlier conversation, begun 2026-03-31 23:50" in llm.last_context

        # The question is given up when the clock says so, and not before.
        now += timedelta(minutes=9)
        await engine.sweep()
        assert len(await store.open_questions()) == 1
        now += timedelta(minutes=2)
        await engine.sweep()
        assert await store.open_questions() == []

        assert await store.runs_since(datetime(2026, 3, 31, tzinfo=settings.tz)) == 2
        assert await store.runs_since(now) == 0
    finally:
        await db.close()


# --- the clock and the days over HTTP (#45) --------------------------------------------------------


@pytest.fixture
async def casa(tmp_path):
    casa = Casa(tmp_path / "casa.db")  # on the clock of America/Sao_Paulo
    casa.llm = FakeLLM()
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    yield casa
    await casa.stop()


async def test_a_device_is_told_the_casas_clock_when_it_enters_and_when_it_opens(casa):
    phone = casa.phone()
    assert (await log_in(phone)).json() == {"id": 1, "name": "Ana", "timezone": "America/Sao_Paulo"}
    assert (await phone.get("/api/me")).json()["timezone"] == "America/Sao_Paulo"


async def test_the_live_feed_says_what_time_it_is(tmp_path):
    """So that a device whose clock is wrong knows by how much."""
    casa = ServedCasa(tmp_path / "casa.db")
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    casa.pass_time(hours=1)
    phone = await casa.logged_in()
    async with live(phone, 0) as news:
        assert (await anext(news))["now"] == "2026-12-01T16:00:00Z"
    await casa.stop()


async def test_the_live_feed_says_the_casas_clock_as_it_is_now(tmp_path):
    casa = ServedCasa(tmp_path / "casa.db")
    await casa.start()
    await casa.identity.set_login("Ana", PASSWORD)
    phone = await casa.logged_in()
    async with live(phone, 0) as news:
        assert (await anext(news))["timezone"] == "America/Sao_Paulo"
    casa.timezone = "America/Manaus"
    await casa.restart()
    phone = await casa.logged_in()
    async with live(phone, 0) as news:
        assert (await anext(news))["timezone"] == "America/Manaus"
    await casa.stop()


def test_the_casas_clock_is_one_setting_which_is_manaus_unless_it_is_set(monkeypatch):
    monkeypatch.delenv("NHEWW_TIMEZONE", raising=False)
    assert Settings(_env_file=None).timezone == "America/Manaus"


async def items(phone) -> list[dict]:
    return (await phone.get("/api/conversa")).json()["items"]


async def tells(casa, phone, text: str, key: str, *turns) -> list[dict]:
    """A message, and what nheww does about it. -> the conversa."""
    casa.llm.queue(*turns)
    assert (await write(phone, text, key)).status_code == 201
    await casa.engine.idle()
    return await items(phone)


async def test_a_line_knows_when_its_message_was_sent(casa):
    ana = await casa.logged_in()
    [message, line] = await tells(casa, ana, "almoço 45 ontem no Sabor Mineiro", "a", use(("record_transaction", LUNCH | {"date": "2026-11-30"})), say("-"))
    assert message["message_at"] == line["message_at"] == "2026-12-01T15:00:00Z"

    # nheww gets to the next one after midnight: the day it was sent is the one that counts.
    casa.now = datetime(2026, 12, 2, 2, 59, tzinfo=UTC)
    casa.llm.queue(use(("record_transaction", LUNCH | {"amount": 60})), say("-"))
    await write(ana, "jantar 60 no Sabor Mineiro", "b")
    casa.now = datetime(2026, 12, 2, 3, 1, tzinfo=UTC)
    await casa.engine.idle()
    line = (await items(ana))[-1]
    assert line["entry"]["date"] == "2026-12-01"
    assert (line["sent_at"], line["message_at"]) == ("2026-12-02T03:01:00Z", "2026-12-02T02:59:00Z")


async def test_what_was_pending_keeps_the_message_that_told_it_and_a_correction_has_its_own(casa):
    ana = await casa.logged_in()
    known = {"kind": "expense", "amount": 45, "counterparty": "Sabor Mineiro", "method": "pix"}
    asks = use(("ask_question", {"question": "Foi referente a quê?", "options": ["Almoço"], "entry": known}))
    [_, waits] = await tells(casa, ana, "pix de 45 no Sabor Mineiro", "a", asks)
    assert waits["pending"] and waits["message_at"] == "2026-12-01T15:00:00Z"

    casa.pass_time(days=2)
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await ana.post("/api/conversa/answer", json={"question": waits["question"]["id"], "option": 0})
    await casa.engine.idle()
    line = (await items(ana))[1]
    assert (line["entry"]["date"], line["message_at"]) == ("2026-12-01", "2026-12-01T15:00:00Z")

    said = await tells(casa, ana, "@nheww o almoço foi 54", "b", use(("update_transaction", {"transaction_id": 1, "amount": 54})), say("✅ Corrigi."))
    assert said[-1]["entry"]["done"] == "atualizado" and said[-1]["message_at"] == "2026-12-03T15:00:00Z"


# --- in the source of the app ------------------------------------------------------------------------

APP = Path(__file__).parents[1] / "web"
# What reads or writes a moment on the clock of the device; and a day made into one of its moments.
DEVICES_CLOCK = re.compile(
    r"DateTimeFormat|RelativeTimeFormat|toLocale(Date|Time)String|to(Date|Time)String"
    r"|\b[gs]et(FullYear|Month|Date|Day|Hours|Minutes|TimezoneOffset)\("
    r"|Date\([^()]*\)\.toLocaleString|T\d\d:\d\d(:\d\d)?[`\"']|new Date\([^()]*,[^()]*\)"
)
ALLOWED = {"clock.ts", "periods.ts"}


def test_only_the_shared_place_of_the_app_makes_days_and_hours_out_of_moments():
    """When this fails: clock.ts says how a date is to be shown, so that it is on the casa's clock."""
    files = [file for folder in ("src", "worker") for file in (APP / folder).glob("*.ts*") if file.name not in ALLOWED]
    assert len(files) > 40
    found = [f"{file.name}: {line.strip()}" for file in files for line in file.read_text(encoding="utf-8").splitlines() if DEVICES_CLOCK.search(line)]
    assert found == []


@pytest.mark.parametrize("written", [
    'new Intl.DateTimeFormat("pt-BR")', "today.setHours(0, 0, 0, 0)", "at.getDate()", "at.toLocaleDateString()", "at.toDateString()",
    "new Date(at).toLocaleString()", "new Date(`${day}T12:00`)", "new Date(2026, 11, 1)",
])
def test_a_date_on_the_clock_of_the_device_is_noticed(written):
    assert DEVICES_CLOCK.search(written)
