from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from nheww.config import Settings
from nheww.models import Inbound
from nheww.scheduler import Scheduler, daytime, next_month_start, week_start
from tests.helpers import ANA, CHAT, say, use


def at(settings, text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=settings.tz)


def test_quiet_hours_push_to_the_morning(settings):
    assert daytime(at(settings, "2026-12-02 15:30")) == at(settings, "2026-12-02 15:30")
    assert daytime(at(settings, "2026-12-02 03:00")) == at(settings, "2026-12-02 08:00")
    assert daytime(at(settings, "2026-12-02 23:10")) == at(settings, "2026-12-03 08:00")


def test_period_starts(settings):
    assert week_start(at(settings, "2026-12-02 15:30")) == at(settings, "2026-11-30 08:00")  # a Wednesday
    assert next_month_start(at(settings, "2026-12-31 23:59")) == at(settings, "2027-01-01 08:00")
    assert next_month_start(at(settings, "2026-01-30 10:00")) == at(settings, "2026-02-01 08:00")


@pytest.fixture
async def asked(engine, llm, transport, db):
    """A question asked on Wednesday 2026-12-02 at 10:00, still open."""
    llm.queue(use(("ask_question", {"question": "Quanto foi o mercado?", "to": "Ana"})), say(""))
    await engine.handle(Inbound(chat_id=CHAT, sender=ANA, message_id=10, text="fui no mercado"))
    await db.execute("UPDATE questions SET asked_at = '2026-12-02 10:00-03'")
    return transport.sent[-1]


async def test_open_question_is_reminded_once_then_expires(settings, store, engine, transport, asked, db):
    scheduler = Scheduler(settings, store, engine)

    # Too early: nothing is sent, and the scheduler sleeps until the reminder is due (22:00 is
    # quiet time, so that is 08:00 the next morning).
    wait = await scheduler.tick(at(settings, "2026-12-02 11:00"))
    assert len(transport.sent) == 1
    assert wait == (at(settings, "2026-12-03 08:00") - at(settings, "2026-12-02 11:00")).total_seconds()

    await scheduler.tick(at(settings, "2026-12-03 08:01"))
    reminder = transport.sent[-1]
    assert reminder["text"] == "⚠️ @ana_s, esta pergunta ainda aguarda resposta."
    assert reminder["reply_to"] == asked["id"]

    await scheduler.tick(at(settings, "2026-12-04 09:00"))
    scheduler.notify()
    await scheduler.tick(at(settings, "2026-12-05 09:00"))
    assert len(transport.sent) == 2  # never nagged twice

    scheduler.notify()
    await scheduler.tick(at(settings, "2026-12-09 10:01"))
    assert await db.fetchval("SELECT status FROM questions") == "expired"


async def test_a_reply_to_the_reminder_reaches_the_same_thread(settings, store, engine, llm, transport, asked, db):
    await Scheduler(settings, store, engine).tick(at(settings, "2026-12-03 09:00"))
    llm.queue(say("Anotado!"))
    await engine.handle(
        Inbound(chat_id=CHAT, sender=ANA, message_id=11, text="foi 250", reply_to_message_id=transport.sent[-1]["id"])
    )
    assert await db.fetchval("SELECT count(*) FROM threads") == 1
    assert "Quanto foi o mercado?" in llm.last_context and "foi 250" in llm.last_context


async def test_scheduler_does_not_touch_the_database_while_nothing_is_due(settings, store, engine, monkeypatch):
    scheduler = Scheduler(settings, store, engine)
    await scheduler.tick(at(settings, "2026-12-02 11:00"))  # first look: no open questions

    async def boom(*_args, **_kwargs):
        raise AssertionError("the database was queried")

    monkeypatch.setattr(store.db, "acquire", boom)
    wait = await scheduler.tick(at(settings, "2026-12-02 11:05"))
    assert wait > timedelta(days=29).total_seconds()  # sleeps, leaving a serverless database asleep


def test_summaries_are_on_unless_switched_off():
    defaults = Settings(_env_file=None, database_url="postgresql://localhost/x")
    assert defaults.weekly_summary is True and defaults.monthly_summary is True
    off = Settings(_env_file=None, database_url="postgresql://localhost/x", NHEWW_WEEKLY_SUMMARY="false")
    assert off.weekly_summary is False and off.monthly_summary is True


async def test_summaries_run_once_per_period_and_not_on_first_start(settings, store, engine, llm, transport):
    settings.weekly_summary = settings.monthly_summary = True
    scheduler = Scheduler(settings, store, engine)

    # First start mid-week: the baseline is recorded, nothing is sent.
    await scheduler.tick(at(settings, "2026-12-02 15:00"))
    assert transport.sent == []
    assert (await store.job_key("weekly"), await store.job_key("monthly")) == ("2026-W49", "2026-12")

    # Next Monday 08:00: the summary goes out, once, even across a restart.
    llm.queue(say("Resumo da semana: R$ 0,00."))
    wait = await scheduler.tick(at(settings, "2026-12-07 08:00"))
    assert transport.texts == ["Resumo da semana: R$ 0,00."]
    assert "send the summary of last week" in llm.last_context
    assert wait == timedelta(days=7).total_seconds()
    await Scheduler(settings, store, engine).tick(at(settings, "2026-12-07 08:30"))
    assert len(transport.sent) == 1

    # The 1st of the month, 08:00 (a Friday): the week's summary that came due, then the closing.
    llm.queue(say("Resumo da semana."), say("Fechamento de dezembro."))
    await Scheduler(settings, store, engine).tick(at(settings, "2027-01-01 08:00"))
    assert transport.texts[1:] == ["Resumo da semana.", "Fechamento de dezembro."]
    assert "send last month's closing" in llm.last_context
