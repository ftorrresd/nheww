"""Things nheww does on its own clock: forgetting threads nobody came back to, trying the queue
again while the model has no credits, the daily, weekly and monthly reports, and the daily
backup of the database.

The loop sleeps until the next moment something is due instead of polling. It looks at the
database only when a thread starts waiting, when a waiting time ends, while the queue is held,
or when a report or a backup is due.

Everything goes by the household's clock (NHEWW_TIMEZONE, by default America/Manaus): the
backup every day at 03:00, the daily report at 10:00, the monthly one on the 1st at 15:00, the
weekly one on Mondays at 16:00. The hours are in config.py.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from .config import BACKUP_HOUR, DAILY_HOUR, MONTHLY_HOUR, WEEKLY_HOUR, Settings
from .db import backup_now
from .engine import Engine
from .store import Store

log = logging.getLogger(__name__)

NOT_YET = "none yet"  # what is remembered of a report before the first one is due
MIN_DELAY = 5.0  # seconds; the loop never spins faster than this
BLOCKED_SWEEP = 60  # seconds before looking again at a thread that could not be forgotten yet

# Instructions for the model (English); what it then writes to people is in Portuguese.
DAILY = (
    "Scheduled task: send the daily report. First yesterday: total spending and total income, "
    "and one line per entry (description, amount, category, who). Then the month so far: total "
    "spending and total income. Be brief. If there were no entries yesterday, say so in one line "
    "and still give the month so far."
)
WEEKLY = (
    "Scheduled task: send the summary of last week (Monday to Sunday): total spending and total "
    "income, the main categories, and anything that deserves attention. Be brief. If there are "
    "no entries in the period, say so in one line."
)
MONTHLY = (
    "Scheduled task: send last month's closing: total spending and total income, the balance, "
    "spending by category with a chart, the comparison with the month before, and one highlight. "
    "If there are no entries in the period, say so in one line."
)


def _at(moment: datetime, hour: int) -> datetime:
    return moment.replace(hour=hour, minute=0, second=0, microsecond=0)


def day_start(now: datetime) -> datetime:
    return _at(now, DAILY_HOUR)


def week_start(now: datetime) -> datetime:
    return _at(now - timedelta(days=now.weekday()), WEEKLY_HOUR)


def month_start(now: datetime) -> datetime:
    return _at(now.replace(day=1), MONTHLY_HOUR)


def next_month_start(now: datetime) -> datetime:
    return month_start(now.replace(day=28) + timedelta(days=4))


class Scheduler:
    def __init__(self, settings: Settings, store: Store, engine: Engine) -> None:
        self.settings = settings
        self.store = store
        self.engine = engine
        self._wake = asyncio.Event()
        self._sweep_at: datetime | None = None  # None = look now
        self._retry_at: datetime | None = None  # next attempt at a held queue
        self._last_keys: dict[str, str | None] = {}
        engine.on_wait = self.notify

    def notify(self) -> None:
        """A thread started waiting, or the queue was held: recompute what is due next."""
        self._sweep_at = None
        self._wake.set()

    async def run(self) -> None:
        while True:
            try:
                delay = await self.tick(datetime.now(self.settings.tz))
            except Exception:
                log.exception("scheduler tick failed")
                delay = 900.0
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass
            self._wake.clear()

    async def tick(self, now: datetime) -> float:
        """Do what is due and return how many seconds until the next thing is."""
        if self._sweep_at is None or now >= self._sweep_at:
            self._sweep_at = await self._sweep(now)
        due = [self._sweep_at]

        retry = await self._credits(now)
        if retry is not None:
            due.append(retry)
        # In the order of their hours, so that a day on which several are due (a Monday the
        # 1st) gets them in that order even if the bot was down when they came due.
        if self.settings.daily_summary:
            start = day_start(now)
            due.append(
                await self._report(
                    "daily", f"{start:%Y-%m-%d}", start, start + timedelta(days=1), DAILY, now
                )
            )
        if self.settings.monthly_summary:
            start = month_start(now)
            due.append(
                await self._report(
                    "monthly", f"{start:%Y-%m}", start, next_month_start(now), MONTHLY, now
                )
            )
        if self.settings.weekly_summary:
            start = week_start(now)
            due.append(
                await self._report(
                    "weekly", f"{start:%G-W%V}", start, start + timedelta(days=7), WEEKLY, now
                )
            )
        if self.settings.backup:
            due.append(await self._backup(now))
        return max(MIN_DELAY, (min(due) - now).total_seconds())

    async def _backup(self, now: datetime) -> datetime:
        """Copy the database once a day, at BACKUP_HOUR or at the first start after it; return
        when the next copy is due. A copy that fails is tried again in an hour."""
        today = _at(now, BACKUP_HOUR)
        if now < today:
            return today
        key = f"{today:%Y-%m-%d}"
        if await self.store.job_key("backup") != key:
            try:
                copy = await backup_now(
                    self.store.db, self.settings.backups, self.settings.backup_keep_days, now
                )
            except Exception:
                log.exception("backup failed; trying again in an hour")
                return now + timedelta(hours=1)
            await self.store.set_job_key("backup", key)
            log.info("backup written: %s", copy)
        return today + timedelta(days=1)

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

    async def _report(
        self,
        name: str,
        key: str,
        starts: datetime,
        next_starts: datetime,
        instruction: str,
        now: datetime,
    ) -> datetime:
        """Send a report once per period; return when the next one is due.

        What is known about a report is the last period it was sent for. When nothing is known
        (the very first start) and the period has already begun, nobody can tell whether its
        report is owed, so nothing is sent and counting starts there. When the period has not
        begun yet, its report is certainly owed, and goes out at its hour."""
        if name not in self._last_keys:
            self._last_keys[name] = await self.store.job_key(name)
        last = self._last_keys[name]
        if now < starts:
            if last is None:
                await self._mark(name, NOT_YET)
            return starts
        retry = now + timedelta(seconds=self.settings.credit_retry_seconds)
        if await self.engine.held():
            return retry  # without credits there is no report: it goes out when they return
        if last != key:
            # Mark the period first, so a crash mid-report can never send it twice.
            await self._mark(name, key)
            if last is not None and not await self.engine.run_task(instruction):
                # The credits ended on this very run: the period is still owed.
                await self._mark(name, last)
                return retry
        return next_starts

    async def _mark(self, name: str, key: str) -> None:
        await self.store.set_job_key(name, key)
        self._last_keys[name] = key
