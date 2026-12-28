"""Everything that depends on what time it is reads the one clock the database was given."""

from datetime import datetime, timedelta

from nheww.conversa import StoredConversa
from nheww.db import Database
from nheww.engine import Engine
from nheww.models import Inbound
from nheww.store import Store
from tests.helpers import ANA, FakeFiles, FakeLLM, let_in, say, use

QUESTION = use(("ask_question", {"question": "Onde foi o almoço, Ana?"}))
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
        assert (await store.conversa())[-1]["standing"].endswith("até 00:09.")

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
