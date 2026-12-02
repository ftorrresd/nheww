"""Things nheww does on its own clock: question reminders and the weekly and monthly summaries.

The loop sleeps until the next moment something is due instead of polling, so it does not keep
a scale-to-zero database awake. It looks at the database only when a question was just asked,
when a reminder or expiry time arrives, or when a summary is due.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from .config import Settings
from .engine import Engine
from .store import Store

log = logging.getLogger(__name__)

DAY_STARTS, DAY_ENDS = 8, 22  # nobody is nudged outside these hours (local time)
SUMMARY_HOUR = 8

# Instructions for the model (English); what it then writes to the group is in Portuguese.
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


def daytime(moment: datetime) -> datetime:
    """The same moment, or the next 08:00 if it falls in the quiet hours."""
    if moment.hour < DAY_STARTS:
        return moment.replace(hour=DAY_STARTS, minute=0, second=0, microsecond=0)
    if moment.hour >= DAY_ENDS:
        return (moment + timedelta(days=1)).replace(
            hour=DAY_STARTS, minute=0, second=0, microsecond=0
        )
    return moment


def week_start(now: datetime) -> datetime:
    monday = now - timedelta(days=now.weekday())
    return monday.replace(hour=SUMMARY_HOUR, minute=0, second=0, microsecond=0)


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=SUMMARY_HOUR, minute=0, second=0, microsecond=0)


def next_month_start(now: datetime) -> datetime:
    return month_start(now.replace(day=28) + timedelta(days=4))


class Scheduler:
    def __init__(self, settings: Settings, store: Store, engine: Engine) -> None:
        self.settings = settings
        self.store = store
        self.engine = engine
        self._wake = asyncio.Event()
        self._questions_at: datetime | None = None  # None = look now
        self._last_keys: dict[str, str | None] = {}
        engine.on_question = self.notify

    def notify(self) -> None:
        """A question was just asked: recompute when the next reminder is due."""
        self._questions_at = None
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
        if self._questions_at is None or now >= self._questions_at:
            self._questions_at = await self._questions(now)
        due = [self._questions_at]
        if self.settings.chat_id is not None:
            if self.settings.weekly_summary:
                start = week_start(now)
                due.append(
                    await self._summary(
                        "weekly", f"{start:%G-W%V}", start, start + timedelta(days=7), WEEKLY, now
                    )
                )
            if self.settings.monthly_summary:
                start = month_start(now)
                due.append(
                    await self._summary(
                        "monthly", f"{start:%Y-%m}", start, next_month_start(now), MONTHLY, now
                    )
                )
        return max(30.0, (min(due) - now).total_seconds())

    async def _questions(self, now: datetime) -> datetime:
        """Remind or expire open questions; return when to look again."""
        look_again = now + timedelta(days=30)
        for question in await self.store.open_questions():
            if question["tg_message_id"] is None:
                continue  # never reached the chat
            asked = question["asked_at"].astimezone(self.settings.tz)
            expires = asked + timedelta(days=self.settings.expire_after_days)
            remind_at = daytime(asked + timedelta(hours=self.settings.remind_after_hours))
            if now >= expires:
                await self.engine.expire(question)
            elif question["reminded_at"] is not None:
                look_again = min(look_again, expires)
            elif now < remind_at:
                look_again = min(look_again, remind_at)
            elif daytime(now) != now:
                look_again = min(look_again, daytime(now))
            else:
                await self.engine.remind(question)
                look_again = min(look_again, expires)
        return look_again

    async def _summary(
        self,
        name: str,
        key: str,
        starts: datetime,
        next_starts: datetime,
        instruction: str,
        now: datetime,
    ) -> datetime:
        """Send a summary once per period; return when the next one is due."""
        if now < starts:
            return starts
        if name not in self._last_keys:
            self._last_keys[name] = await self.store.job_key(name)
        last = self._last_keys[name]
        if last != key:
            # Mark the period first, so a crash mid-summary can never send it twice.
            await self.store.set_job_key(name, key)
            self._last_keys[name] = key
            if last is not None:  # the very first start only sets the baseline
                await self.engine.run_task(self.settings.chat_id, instruction)
        return next_starts
