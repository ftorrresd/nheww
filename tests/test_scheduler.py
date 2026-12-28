from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from nheww.config import Settings
from nheww.engine import MSG_CREDITS_BACK, MSG_NO_CREDITS
from nheww.files import KeptFiles
from nheww.llm import OutOfCredits
from nheww.models import Inbound
from nheww.scheduler import Scheduler
from tests.helpers import ANA, ago, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}


def at(settings, text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=settings.tz)


def text(message_id: int, body: str) -> Inbound:
    return Inbound(ANA.id, key=str(message_id), text=body)


def test_the_household_lives_on_the_manaus_clock_unless_another_is_set():
    assert Settings(_env_file=None).timezone == "America/Manaus"
    assert Settings(_env_file=None, NHEWW_TIMEZONE="America/Sao_Paulo").tz == ZoneInfo("America/Sao_Paulo")


async def test_a_waiting_thread_is_forgotten_when_its_time_ends(settings, store, engine, llm, conversa, db, ana):
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    now = datetime.now(settings.tz)
    assert await scheduler.tick(now) > timedelta(days=29).total_seconds()  # nothing waits

    llm.queue(use(("ask_question", {"question": "Quanto foi o mercado?", "options": ["100", "200"]})))
    await engine.handle(text(10, "fui no mercado"))
    question = conversa.sent[-1]

    # Asking the question woke the scheduler: it now sleeps until that thread's ten minutes end.
    wait = await scheduler.tick(now)
    assert timedelta(minutes=9).total_seconds() < wait <= timedelta(minutes=10, seconds=5).total_seconds()
    assert await db.fetchval("SELECT status FROM threads") == "open"

    # Ten minutes later nobody came back: the thread and its question go, and the conversa
    # says so to Ana, under the question that was left unanswered.
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))
    scheduler.notify()
    wait = await scheduler.tick(datetime.now(settings.tz))
    assert await db.fetchval("SELECT status FROM threads") == "expired"
    assert await db.fetchval("SELECT status FROM questions") == "expired"
    told = conversa.notices[-1]
    assert (told["person"], told["reply_to"]) == (ana.id, question["id"])
    # The question came before anything was recorded (there was no amount), and the notice says
    # so, with the time the thread waited until.
    until = (await db.fetchval("SELECT waiting_until FROM threads")).astimezone(settings.tz)
    assert told["text"] == (
        f"⚠️ Não recebi resposta até {until:%H:%M} e nenhum lançamento foi registrado. "
        "Quando puder, envie a mensagem novamente."
    )
    assert wait > timedelta(days=29).total_seconds()


async def test_a_thread_kept_for_a_queued_message_is_looked_at_again_soon(settings, store, engine, llm, db, ana):
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    llm.queue(use(("ask_question", {"question": "Quanto foi o mercado?"})))
    await engine.handle(text(10, "fui no mercado"))
    await store.receive(text(11, "250"))
    await db.execute("UPDATE threads SET waiting_until = ?1", ago(seconds=1))

    wait = await scheduler.tick(datetime.now(settings.tz))
    assert await db.fetchval("SELECT status FROM threads") == "open" and wait == 60.0


async def test_scheduler_does_not_touch_the_database_while_nothing_is_due(settings, store, engine, monkeypatch):
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    await scheduler.tick(at(settings, "2026-12-02 11:00"))  # first look: nothing waits, no hold

    def boom(*_args, **_kwargs):
        raise AssertionError("the database was queried")

    # Every statement goes through one of these two.
    monkeypatch.setattr(store.db, "rows", boom)
    monkeypatch.setattr(store.db, "run", boom)
    wait = await scheduler.tick(at(settings, "2026-12-02 11:05"))
    # It sleeps on: nothing waits and nothing is due, for as long as it ever sleeps.
    assert wait == timedelta(days=30, minutes=-5).total_seconds()


async def test_a_held_queue_is_tried_again_until_the_model_answers(settings, store, engine, llm, conversa, db, ana):
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    now = at(settings, "2026-12-02 11:00")
    llm.queue(OutOfCredits("insufficient balance"))
    await engine.handle(text(10, "paguei 45 no almoço"))
    assert conversa.texts == [MSG_NO_CREDITS]

    # The hold has just begun: the first retry is a minute away, not at once.
    assert await scheduler.tick(now) == 60.0
    assert len(llm.requests) == 1

    # A minute later it tries, still without credits, and schedules the next attempt.
    llm.queue(OutOfCredits("still nothing"))
    assert await scheduler.tick(now + timedelta(seconds=60)) == 60.0
    assert len(llm.requests) == 2 and conversa.texts == [MSG_NO_CREDITS]

    # Too early for another attempt.
    assert await scheduler.tick(now + timedelta(seconds=90)) == 30.0
    assert len(llm.requests) == 2

    # Credits are back: the queue is worked, everyone is told, and the retries stop.
    llm.queue(say("Certo."))
    wait = await scheduler.tick(now + timedelta(seconds=120))
    assert conversa.texts == [MSG_NO_CREDITS, MSG_CREDITS_BACK, "Certo."]
    assert not await engine.held() and wait > timedelta(days=29).total_seconds()
    assert await db.fetchval("SELECT count(*) FROM inbox WHERE status = 'queued'") == 0


async def test_nheww_writes_to_nobody_on_its_own_at_any_hour(settings, store, engine, llm, conversa, ana, bruno):
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    # From a Sunday to a Tuesday through a Monday the 1st, hour by hour: a day, a week and a
    # month begin, and there is nothing to send and nothing to ask the model.
    start = at(settings, "2027-01-31 00:00")
    for hour in range(72):
        await scheduler.tick(start + timedelta(hours=hour))
    assert conversa.items == [] and llm.requests == [] and llm.routed == []


async def test_a_hold_with_nothing_queued_ends_when_the_model_answers_again(settings, store, engine, llm, conversa, ana):
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    now = at(settings, "2026-12-07 16:00")
    # The credits end after the entry was saved: the message is finished, so the queue is held
    # with nothing in it.
    llm.queue(use(("record_transaction", LUNCH)), OutOfCredits("gone mid-run"))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))
    assert await engine.held() and await store.queued_count() == 0
    sent = len(conversa.sent)
    assert await scheduler.tick(now) == 60.0

    # The retry asks the model something tiny. Still no credits, and nobody is told again.
    llm.route(OutOfCredits("still nothing"))
    assert await scheduler.tick(now + timedelta(seconds=60)) == 60.0
    assert llm.routed[1:] == ["ping"] and await engine.held() and len(conversa.sent) == sent

    # The next time it answers: everyone is told, once.
    llm.route('{"ok": true}')
    await scheduler.tick(now + timedelta(seconds=120))
    assert conversa.texts[sent:] == [MSG_CREDITS_BACK] and not await engine.held()


async def test_the_database_is_copied_once_a_day_at_three(settings, store, engine, tmp_path, monkeypatch):
    settings.backup, settings.backup_dir = True, tmp_path / "copies"
    folder = settings.backup_dir
    scheduler = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
    # Before 03:00 nothing is copied, and the scheduler sleeps until then.
    assert await scheduler.tick(at(settings, "2026-12-02 02:00")) == 3600
    assert not folder.exists()
    # At 03:00 (or at the first start after it): one copy, and the next one is tomorrow's.
    assert await scheduler.tick(at(settings, "2026-12-02 03:00")) == 24 * 3600
    assert [p.name for p in folder.iterdir()] == ["nheww-2026-12-02_0300.db"]
    # Later the same day, even after a restart, there is no second copy.
    again = Scheduler(settings, store, engine, KeptFiles(settings.files, store))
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
