from __future__ import annotations

from datetime import UTC, datetime, timedelta

from nheww.config import Settings
from nheww.engine import MSG_CREDITS_BACK, MSG_NO_CREDITS
from nheww.llm import OutOfCredits
from nheww.models import Inbound
from nheww.scheduler import Scheduler, day_start, month_start, next_month_start, week_start
from tests.helpers import ANA, ago, say, use


def at(settings, text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=settings.tz)


def text(message_id: int, body: str) -> Inbound:
    return Inbound(chat_id=111, sender=ANA, message_id=message_id, text=body)


def test_period_starts(settings):
    wednesday = at(settings, "2026-12-02 15:30")
    assert day_start(wednesday) == at(settings, "2026-12-02 10:00")
    assert week_start(wednesday) == at(settings, "2026-11-30 16:00")  # that week's Monday
    assert month_start(wednesday) == at(settings, "2026-12-01 15:00")
    assert next_month_start(at(settings, "2026-12-31 23:59")) == at(settings, "2027-01-01 15:00")
    assert next_month_start(at(settings, "2026-01-30 10:00")) == at(settings, "2026-02-01 15:00")


def test_reports_are_on_unless_switched_off():
    defaults = Settings(_env_file=None)
    assert (defaults.daily_summary, defaults.weekly_summary, defaults.monthly_summary) == (True, True, True)
    off = Settings(_env_file=None, NHEWW_DAILY_SUMMARY="false")
    assert (off.daily_summary, off.weekly_summary, off.monthly_summary) == (False, True, True)


def test_report_hours_are_on_the_manaus_clock_unless_another_is_set():
    manaus = Settings(_env_file=None)
    assert manaus.timezone == "America/Manaus"
    # Monday 7 December 2026, 08:00 in Manaus, which is four hours behind UTC all year.
    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC).astimezone(manaus.tz)
    assert day_start(now).astimezone(UTC) == datetime(2026, 12, 7, 14, 0, tzinfo=UTC)  # 10:00
    assert month_start(now).astimezone(UTC) == datetime(2026, 12, 1, 19, 0, tzinfo=UTC)  # 15:00
    assert week_start(now).astimezone(UTC) == datetime(2026, 12, 7, 20, 0, tzinfo=UTC)  # 16:00

    elsewhere = Settings(_env_file=None, NHEWW_TIMEZONE="America/Sao_Paulo")
    assert day_start(now.astimezone(elsewhere.tz)).astimezone(UTC) == datetime(2026, 12, 7, 13, 0, tzinfo=UTC)


async def test_a_waiting_thread_is_forgotten_when_its_time_ends(settings, store, engine, llm, transport, db, ana):
    scheduler = Scheduler(settings, store, engine)
    now = datetime.now(settings.tz)
    assert await scheduler.tick(now) > timedelta(days=29).total_seconds()  # nothing waits

    llm.queue(use(("ask_question", {"question": "Quanto foi o mercado?", "options": ["100", "200"]})))
    await engine.handle(text(10, "fui no mercado"))
    question = transport.sent[-1]

    # Asking the question woke the scheduler: it now sleeps until that thread's ten minutes end.
    wait = await scheduler.tick(now)
    assert timedelta(minutes=9).total_seconds() < wait <= timedelta(minutes=10, seconds=5).total_seconds()
    assert await db.fetchval("SELECT status FROM threads") == "open"

    # Ten minutes later nobody came back: the thread, its question and its buttons go, and Ana
    # is told, under the question that was left unanswered.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    scheduler.notify()
    wait = await scheduler.tick(datetime.now(settings.tz))
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    assert await db.fetchval("SELECT status FROM questions") == "expired"
    assert transport.cleared == [question["id"]]
    told = transport.notices[-1]
    assert (told["chat"], told["reply_to"]) == (111, question["id"])
    # The question came before anything was recorded (there was no amount), and the notice says
    # so, with the time the thread waited until.
    until = (await db.fetchval("SELECT waiting_until FROM threads")).astimezone(settings.tz)
    assert told["text"] == (
        f"⚠️ Assunto 1: não recebi resposta até {until:%H:%M} e nenhum lançamento foi registrado. "
        "Quando puder, envie a mensagem novamente."
    )
    assert wait > timedelta(days=29).total_seconds()


async def test_a_thread_kept_for_a_queued_message_is_looked_at_again_soon(settings, store, engine, llm, db, ana):
    scheduler = Scheduler(settings, store, engine)
    llm.queue(use(("ask_question", {"question": "Quanto foi o mercado?"})))
    await engine.handle(text(10, "fui no mercado"))
    await store.enqueue(ana.id, 111, 11, text(11, "250").payload())
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))

    wait = await scheduler.tick(datetime.now(settings.tz))
    assert await db.fetchval("SELECT status FROM threads") == "open" and wait == 60.0


async def test_scheduler_does_not_touch_the_database_while_nothing_is_due(settings, store, engine, monkeypatch):
    settings.daily_summary = settings.weekly_summary = settings.monthly_summary = True
    scheduler = Scheduler(settings, store, engine)
    await scheduler.tick(at(settings, "2026-12-02 11:00"))  # first look: nothing waits, no hold

    def boom(*_args, **_kwargs):
        raise AssertionError("the database was queried")

    # Every statement goes through one of these two.
    monkeypatch.setattr(store.db, "rows", boom)
    monkeypatch.setattr(store.db, "run", boom)
    wait = await scheduler.tick(at(settings, "2026-12-02 11:05"))
    # It sleeps until tomorrow's daily report.
    assert wait == timedelta(hours=22, minutes=55).total_seconds()


async def test_a_held_queue_is_tried_again_until_the_model_answers(settings, store, engine, llm, transport, db, ana):
    scheduler = Scheduler(settings, store, engine)
    now = at(settings, "2026-12-02 11:00")
    llm.queue(OutOfCredits("insufficient balance"))
    await engine.handle(text(10, "paguei 45 no almoço"))
    assert transport.texts == [MSG_NO_CREDITS]

    # The hold has just begun: the first retry is a minute away, not at once.
    assert await scheduler.tick(now) == 60.0
    assert len(llm.requests) == 1

    # A minute later it tries, still without credits, and schedules the next attempt.
    llm.queue(OutOfCredits("still nothing"))
    assert await scheduler.tick(now + timedelta(seconds=60)) == 60.0
    assert len(llm.requests) == 2 and transport.texts == [MSG_NO_CREDITS]

    # Too early for another attempt.
    assert await scheduler.tick(now + timedelta(seconds=90)) == 30.0
    assert len(llm.requests) == 2

    # Credits are back: the queue is worked, everyone is told, and the retries stop.
    llm.queue(say("Certo."))
    wait = await scheduler.tick(now + timedelta(seconds=120))
    assert transport.texts == [MSG_NO_CREDITS, MSG_CREDITS_BACK, "Certo."]
    assert not await engine.held() and wait > timedelta(days=29).total_seconds()
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'queued'") == 0


async def test_reports_run_once_per_period_and_go_to_everyone(settings, store, engine, llm, transport, ana, bruno):
    settings.daily_summary = settings.weekly_summary = settings.monthly_summary = True
    scheduler = Scheduler(settings, store, engine)

    # First start on a Wednesday afternoon. Every period has already begun, so nobody can tell
    # whether its report is owed: nothing is sent, and counting starts here.
    wait = await scheduler.tick(at(settings, "2026-12-02 15:30"))
    assert transport.sent == []
    assert [await store.job_key(name) for name in ("daily", "weekly", "monthly")] == ["2026-12-02", "2026-W49", "2026-12"]
    assert wait == timedelta(hours=18, minutes=30).total_seconds()  # until tomorrow, 10:00

    # Thursday 10:00: the daily report goes out to both, once, even across a restart.
    llm.queue(say("Ontem: R$ 0,00."))
    wait = await scheduler.tick(at(settings, "2026-12-03 10:00"))
    assert [(m["chat"], m["text"]) for m in transport.sent] == [(111, "Ontem: R$ 0,00."), (222, "Ontem: R$ 0,00.")]
    assert "send the daily report" in llm.last_context
    assert "You are talking to: nobody: this is a scheduled task, sent to everyone" in llm.last_context
    assert wait == timedelta(days=1).total_seconds()
    await Scheduler(settings, store, engine).tick(at(settings, "2026-12-03 10:30"))
    assert len(transport.sent) == 2
    # A report opens no thread of anyone's: there is nothing to announce or to close.
    assert transport.notices == []

    # Monday: the daily report at 10:00, and the week's summary at 16:00, not before.
    llm.queue(say("Ontem: nada."))
    wait = await scheduler.tick(at(settings, "2026-12-07 10:00"))
    assert transport.to(111)[-1] == "Ontem: nada." and wait == timedelta(hours=6).total_seconds()
    llm.queue(say("Resumo da semana."))
    wait = await scheduler.tick(at(settings, "2026-12-07 16:00"))
    assert transport.to(222)[-1] == "Resumo da semana." and "send the summary of last week" in llm.last_context
    assert wait == timedelta(hours=18).total_seconds()  # Tuesday's daily report

    # The 1st of the month (a Friday), after weeks switched off. At 10:00: that day's report,
    # and one summary for the weeks that came due meanwhile. The closing waits for 15:00.
    llm.queue(say("Ontem: nada."), say("Resumo da semana."))
    wait = await scheduler.tick(at(settings, "2027-01-01 10:00"))
    assert transport.to(111)[-2:] == ["Ontem: nada.", "Resumo da semana."]
    assert wait == timedelta(hours=5).total_seconds()
    llm.queue(say("Fechamento de dezembro."))
    await scheduler.tick(at(settings, "2027-01-01 15:00"))
    assert transport.to(111)[-1] == "Fechamento de dezembro." and "send last month's closing" in llm.last_context

    # A Monday that is also the 1st, back at 17:00 after a day switched off: the three reports
    # that came due go out in the order of their hours. Days that were missed are not made up.
    llm.queue(say("Ontem."), say("Fechamento de janeiro."), say("Resumo da semana."))
    await Scheduler(settings, store, engine).tick(at(settings, "2027-02-01 17:00"))
    assert transport.to(222)[-3:] == ["Ontem.", "Fechamento de janeiro.", "Resumo da semana."]
    asked = [request[1]["content"] for request in llm.requests[-3:]]
    assert ["daily report" in asked[0], "last month's closing" in asked[1], "summary of last week" in asked[2]] == [True] * 3
    assert len(llm.requests) == 9  # one run per report, and none besides


async def test_a_bot_started_before_the_hour_sends_that_days_report(settings, store, engine, llm, transport, ana):
    settings.daily_summary = True
    scheduler = Scheduler(settings, store, engine)

    # The very first start, at 09:00: today's report is not due yet, so it is certainly owed.
    assert await scheduler.tick(at(settings, "2026-12-02 09:00")) == 3600.0
    assert transport.sent == [] and await store.job_key("daily") == "none yet"

    llm.queue(say("Ontem: nada."))
    await scheduler.tick(at(settings, "2026-12-02 10:00"))
    assert transport.texts == ["Ontem: nada."] and await store.job_key("daily") == "2026-12-02"


async def test_a_report_that_is_switched_off_is_not_sent(settings, store, engine, llm, transport, ana):
    settings.weekly_summary = True  # the daily and the monthly stay off
    scheduler = Scheduler(settings, store, engine)
    await scheduler.tick(at(settings, "2026-11-25 09:00"))  # a Wednesday: the baseline
    # Tuesday the 1st at 18:00: only the week's summary, which came due the day before.
    llm.queue(say("Resumo da semana."))
    await scheduler.tick(at(settings, "2026-12-01 18:00"))
    assert transport.texts == ["Resumo da semana."] and len(llm.requests) == 1
    assert await store.job_key("daily") is None and await store.job_key("monthly") is None


async def test_a_report_that_meets_no_credits_is_still_owed(settings, store, engine, llm, transport, ana):
    settings.weekly_summary = True
    scheduler = Scheduler(settings, store, engine)
    await scheduler.tick(at(settings, "2026-12-02 15:00"))  # baseline: week 49

    # Monday: the summary is due, but the model has no credits. The week is not marked as done.
    llm.queue(OutOfCredits("insufficient balance"))
    assert await scheduler.tick(at(settings, "2026-12-07 16:00")) == 60.0
    assert transport.texts == [MSG_NO_CREDITS] and await store.job_key("weekly") == "2026-W49"

    # While the hold lasts the summary is not attempted.
    assert await scheduler.tick(at(settings, "2026-12-07 16:01")) == 60.0
    assert len(llm.requests) == 1

    # Nothing is queued, so the retry asks the model something tiny. Still no credits.
    llm.route(OutOfCredits("still nothing"))
    assert await scheduler.tick(at(settings, "2026-12-07 16:02")) == 60.0
    assert llm.routed == ["ping"] and await engine.held() and len(transport.sent) == 1

    # The next time it answers: everyone is told, and the summary that was owed goes out.
    llm.route('{"ok": true}')
    llm.queue(say("Resumo da semana."))
    await scheduler.tick(at(settings, "2026-12-07 16:03"))
    assert transport.texts == [MSG_NO_CREDITS, MSG_CREDITS_BACK, "Resumo da semana."]
    assert await store.job_key("weekly") == "2026-W50" and not await engine.held()


async def test_the_database_is_copied_once_a_day_at_three(settings, store, engine, tmp_path, monkeypatch):
    settings.backup, settings.backup_dir = True, tmp_path / "copies"
    folder = settings.backup_dir
    scheduler = Scheduler(settings, store, engine)
    # Before 03:00 nothing is copied, and the scheduler sleeps until then.
    assert await scheduler.tick(at(settings, "2026-12-02 02:00")) == 3600
    assert not folder.exists()
    # At 03:00 (or at the first start after it): one copy, and the next one is tomorrow's.
    assert await scheduler.tick(at(settings, "2026-12-02 03:00")) == 24 * 3600
    assert [p.name for p in folder.iterdir()] == ["nheww-2026-12-02_0300.db"]
    # Later the same day, even after a restart, there is no second copy.
    again = Scheduler(settings, store, engine)
    await again.tick(at(settings, "2026-12-02 15:00"))
    assert len(list(folder.iterdir())) == 1 and await store.job_key("backup") == "2026-12-02"

    # A copy that fails is tried again in an hour, and the day is not marked as done.
    async def full_disk(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr("nheww.scheduler.backup_now", full_disk)
    assert await again.tick(at(settings, "2026-12-03 03:00")) == 3600
    assert await store.job_key("backup") == "2026-12-02"
    monkeypatch.undo()
    await again.tick(at(settings, "2026-12-03 04:00"))
    assert sorted(p.name for p in folder.iterdir()) == ["nheww-2026-12-02_0300.db", "nheww-2026-12-03_0400.db"]
