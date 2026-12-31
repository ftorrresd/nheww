"""Things nheww does on its own clock: forgetting threads nobody came back to, trying the queue
again while the model has no credits, listening again to an audio that could not be transcribed,
erasing what was excluded 30 days ago, putting in the conversa what is expected on its day
(confirming.py), telling the relatórios whose hour has come (relatorios.py), beginning a conferência ten minutes after its last file and ending one that nobody answered for three days, reminding of questions nobody answered and of what is due, and reading what is
left of the model's credits (credits.py). The nightly backup has a clock of its own (nightly.py).

The loop sleeps until the next moment something is due instead of polling. It looks at the
database only when a thread starts waiting, when a waiting time ends, while the queue is held,
when an exclusion becomes final, when the day of a previsto begins, at the hour of a relatório, at 10:00 for the reminders, or when the credits are to be read.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from . import confirming, exclusion
from .conferencias import SILENCE
from .config import Settings
from .credits import Credits
from .engine import STOPPED_AFTER, Engine
from .files import KeptFiles
from .notifications import Notifications
from .store import Store

log = logging.getLogger(__name__)

MIN_DELAY = 5.0  # seconds; the loop never spins faster than this
LATE = 60.0  # seconds after which it should have woken by now
BLOCKED_SWEEP = 60  # seconds before looking again at a thread that could not be forgotten yet


class Scheduler:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        engine: Engine,
        files: KeptFiles,
        notifications: Notifications | None = None,
        credits: Credits | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.engine = engine
        self.files = files
        self.notifications = notifications
        self.credits = credits
        self._wake = asyncio.Event()
        self._sweep_at: datetime | None = None  # None = look now
        self._erase_at: datetime | None = None  # None = look now
        self._again_at: datetime | None = None  # None = look now
        self._due_at: datetime | None = None  # None = look now
        self._silent_at: datetime | None = None  # None = look now
        self._begin_at: datetime | None = None  # None = nothing begins by itself (Engine.may_begin)
        store.on_fixos = self._fixos_changed
        self._tell_at: datetime | None = None  # None = look now
        store.on_relatorios = self._relatorios_changed
        self._retry_at: datetime | None = None  # next attempt at a held queue
        self._tick_began: float | None = None  # on the engine's clock; None = asleep
        self._wakes_by = float("inf")
        self._ended = False
        engine.on_wait = self.notify
        engine.on_withdrawn = self.erase

    def notify(self) -> None:
        """A thread started waiting, an event or a relatório waits for another try, an extrato was read, or the queue was held:
        recompute what is due next."""
        self._sweep_at = self._again_at = self._tell_at = None
        self._wake.set()

    def erase(self) -> None:
        """A message was deleted: its files are to go from the disk now."""
        self._erase_at = None
        self._wake.set()

    def _fixos_changed(self) -> None:
        self._due_at = None
        self._wake.set()

    def _relatorios_changed(self) -> None:
        self._tell_at = None
        self._wake.set()

    async def run(self) -> None:
        try:
            while True:
                await self._look_and_sleep()
        finally:
            self._ended = True

    def stopped(self) -> bool:
        """Did it end, sleep past its time, or never come back from something it does? Trying a
        held queue again works through all of it, which counts for as long as the queue moves."""
        now = self.engine.monotonic()
        if self._tick_began is not None:
            return self._ended or now - max(self._tick_began, self.engine.moved_at) > STOPPED_AFTER
        return self._ended or now > self._wakes_by

    async def _look_and_sleep(self) -> None:
        self._tick_began = self.engine.monotonic()
        try:
            delay = await self.tick(datetime.now(self.settings.tz))
        except Exception:
            log.exception("scheduler tick failed")
            delay = 900.0
        self._wakes_by = self.engine.monotonic() + delay + LATE
        self._tick_began = None
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=delay)
        except TimeoutError:
            pass
        self._wake.clear()

    async def tick(self, now: datetime) -> float:
        """Do what is due and return how many seconds until the next thing is."""
        if self._tell_at is None or now >= self._tell_at:
            self._tell_at = self._tell(
                now
            )  # first: it waits for nothing, and the queue may be long
        if self._again_at is None or now >= self._again_at:
            self._again_at = await self._again(now)  # first: threads may wait after it
        if self._sweep_at is None or now >= self._sweep_at:
            self._sweep_at = await self._sweep(now)
        if self._erase_at is None or now >= self._erase_at:
            self._erase_at = await self._erase(now)
        if self._due_at is None or now >= self._due_at:
            self._due_at = self._show_due(now)
        if self._silent_at is None or now >= self._silent_at:
            self._silent_at = self._end_silent(now)
        whens = (
            self._sweep_at,
            self._erase_at,
            self._again_at,
            self._due_at,
            self._silent_at,
            self._tell_at,
        )
        # One that `notify` took back just now is not there: it wakes this anyway.
        due = [at for at in whens if at is not None]
        if (think_at := self.engine.think_at) is not None:
            if now >= think_at:
                await self.engine.think_again()
            else:
                due.append(think_at.astimezone(self.settings.tz))
        if (read_at := self.engine.read_at) is not None:
            if now >= read_at:
                await self.engine.read_on()
            else:
                due.append(read_at.astimezone(self.settings.tz))
        if self.engine.may_begin or (self._begin_at is not None and now >= self._begin_at):
            self._begin_at = await self._begin(now)
        if self._begin_at is not None:
            due.append(self._begin_at)
        if self.notifications is not None:
            due.append(self._remind(self.notifications, now))

        retry = await self._credits(now)
        if retry is not None:
            due.append(retry)
        if self.credits is not None:
            due.append(await self.credits.look(now))
        return max(MIN_DELAY, (min(due) - now).total_seconds())

    async def _begin(self, now: datetime) -> datetime | None:
        """Begin a conferência ten minutes after its last file; return when to look again."""
        try:
            at = await self.engine.begin_alone(now)
        except Exception:
            log.exception("could not begin a conferência; trying again in an hour")
            return now + timedelta(hours=1)
        return at and at.astimezone(self.settings.tz)

    def _end_silent(self, now: datetime) -> datetime:
        """End a conferência that nobody answers; return when to look again. One that begins to ask after this look is not
        due before the next one: that comes within as long as it may be silent for."""
        try:
            at = self.engine.conferencias.end_silent(now)
        except Exception:
            log.exception("could not end a conferência; trying again in an hour")
            return now + timedelta(hours=1)
        return at.astimezone(self.settings.tz) if at is not None else now + SILENCE

    def _show_due(self, now: datetime) -> datetime:
        """Put the previstos of today in the conversa, and the ones of the days nheww was off;
        return when the next day of one begins."""
        try:
            day = confirming.show_due(self.store)
        except Exception:
            log.exception("could not show what is expected today; trying again in an hour")
            return now + timedelta(hours=1)
        if day is None:
            return now + timedelta(days=30)
        return datetime(day.year, day.month, day.day, tzinfo=self.settings.tz)

    def _tell(self, now: datetime) -> datetime:
        """Begin with the relatórios that are due; return when the next one is."""
        try:
            at = self.engine.relatorios.look_at()
            if self.engine.relatorios.due():
                self.engine.tell()
        except Exception:
            log.exception("could not look for the relatórios that are due; trying again in an hour")
            return now + timedelta(hours=1)
        return at.astimezone(self.settings.tz) if at else now + timedelta(days=30)

    def _remind(self, notifications: Notifications, now: datetime) -> datetime:
        try:
            return notifications.remind(now)
        except Exception:
            log.exception("could not remind of the questions that wait; trying again in an hour")
            return now + timedelta(hours=1)

    async def _erase(self, now: datetime) -> datetime:
        """Erase for good what was excluded too long ago to be brought back, and then the
        files nobody has any more; return when to look again. What is excluded after this look is not due before the next one: that comes
        within as many days as an exclusion can be undone for."""
        try:
            due = exclusion.erase_final(self.store, now)
            file_due = await self.files.tidy(now)
        except Exception:
            log.exception("erasing an excluded entry or a file failed; trying again in an hour")
            return now + timedelta(hours=1)
        look = now + timedelta(days=exclusion.DAYS)
        return min(at for at in (due, file_due, look) if at)

    async def _sweep(self, now: datetime) -> datetime:
        """Forget the threads whose waiting time is over; return when the next one ends."""
        await self.engine.sweep()
        ends = await self.store.next_expiry()
        if ends is None:
            return now + timedelta(days=30)
        if ends <= now:
            # Kept on purpose: its person has a message in the queue that may be the answer.
            return now + timedelta(seconds=BLOCKED_SWEEP)
        return ends.astimezone(self.settings.tz)

    async def _again(self, now: datetime) -> datetime:
        """Work on the events whose time for another try has come; return when the next one's
        does. While the queue is held they wait with the rest of it, and go on with it."""
        at = await self.store.next_try()
        if at is not None and at <= now:
            if not await self.engine.held():
                await self.engine.drain()
            at = await self.store.next_try()
        return at if at is not None and at > now else now + timedelta(days=30)

    async def _credits(self, now: datetime) -> datetime | None:
        """While the queue is held, try it again from time to time; return the next attempt."""
        if not await self.engine.held():
            self._retry_at = None
            return None
        pause = timedelta(seconds=self.settings.credit_retry_seconds)
        if self._retry_at is None:
            self._retry_at = now + pause  # the hold has just begun: no point in trying at once
        elif now >= self._retry_at:
            await self.engine.retry()
            self._retry_at = now + pause if await self.engine.held() else None
        return self._retry_at
