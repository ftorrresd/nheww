"""The credits of the model: a warning while there is still time to add more, and who is told when
they run out.

**Before.** The scheduler calls `look`. It reads what is left in the account with the provider once a
day, or an hour after the last time if nheww was used since. When that is less than the limit
(NHEWW_LOW_CREDITS), the conversa says so and everyone is notified, once: again only after a reading
that found enough, which takes somebody adding credits.

**When they run out** it is the engine that notices, because the model refuses a call, and that says
so in the conversa and holds the queue. Here everyone is notified of it. An account with nothing left
is therefore no reason for a warning, and while the queue is held nothing is read.

What is left is told in the conversa and in notifications, and is in no log. The database remembers
only whether it was enough, and when it was read.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal

from .engine import Engine
from .llm import Account, Balance
from .notifications import Notice, Notifications
from .store import Store
from .text import fmt_money

log = logging.getLogger(__name__)

IDLE, USED = timedelta(days=1), timedelta(hours=1)  # between two readings
READ_AT, STATE = "balance-read", "balance"  # rows of jobs: when, and "low" or "enough"
TAG = "creditos"  # "they ran out" takes the place of "they are running low" on the screen

OUT = "Os créditos do modelo de linguagem acabaram e parei de ler a conversa."


def low(balance: Balance) -> str:
    amounts = [fmt_money(amount, name) for name, amount in balance.left.items() if amount > 0]
    return f"Os créditos do modelo de linguagem estão acabando: restam {' e '.join(amounts)}."


def low_in_the_conversa(balance: Balance) -> str:
    return (
        f"⚠️ {low(balance)} Para que eu não pare de ler a conversa, "
        f"adicionem mais em {balance.add_at}"
    )


class Credits:
    def __init__(
        self,
        limit: Decimal,
        store: Store,
        engine: Engine,
        account: Account | None,
        notifications: Notifications,
    ) -> None:
        """`limit` is in whatever currency the account is in. Without an `account` (dev mode
        without the model's key) nothing is read."""
        self._limit, self._store, self._engine = limit, store, engine
        self._account, self._notifications = account, notifications
        self._read_at: datetime | None = None  # None = not known, or never
        # What engine.moved_at was at the last reading. None = there was none that this process knows
        # to have worked: nheww counts as used since, and it is read again after an hour.
        self._used: float | None = None
        engine.on_hold = self._ran_out

    def _ran_out(self, place: int | None) -> None:
        """The hold is marked in the database by now, so no restart tells it again."""
        self._tell(OUT, place)

    def _tell(self, body: str, place: int | None) -> None:
        now = self._store.db.clock()
        self._notifications.send(Notice("nheww", body, now, place, TAG))

    async def look(self, now: datetime) -> datetime:
        """Read what is left if it is time to. -> when to look again. Never raises."""
        if self._account is None:
            return now + timedelta(days=30)
        try:
            if await self._engine.held():
                return now + USED
            due = await self._due(now)
            if now < due:
                # nheww may be used until then, which nobody tells this of.
                return min(due, now + USED)
            # Marked before it is read, so that one that fails, or that nheww stops in the middle
            # of, also waits for its hour.
            await self._store.set_job_key(READ_AT, now.isoformat())
            self._read_at, self._used, used = now, None, self._engine.moved_at
            await self._weigh(await self._account.balance())
            self._used = used
        except Exception as exc:
            # Its name only: an error may quote the key or the account.
            log.warning("could not read what is left of the credits: %s", type(exc).__name__)
        return now + USED

    async def _due(self, now: datetime) -> datetime:
        if self._read_at is None:
            kept = await self._store.job_key(READ_AT)
            self._read_at = datetime.fromisoformat(kept) if kept else None
        if self._read_at is None or self._read_at > now:  # never, or the clock was put back
            return now
        return self._read_at + (USED if self._engine.moved_at != self._used else IDLE)

    async def _weigh(self, balance: Balance) -> None:
        amounts = balance.left.values()
        none_left = not balance.available or all(amount <= 0 for amount in amounts)
        # They may also have run out while it was read. The conversa says that already.
        if none_left or await self._engine.held():
            return
        # Amounts in different currencies cannot be added up: one that is enough is enough.
        state = "enough" if any(amount >= self._limit for amount in amounts) else "low"
        if state == await self._store.job_key(STATE):
            return
        place = None
        with self._store.db.transaction():
            await self._store.set_job_key(STATE, state)
            if state == "low":
                place = await self._engine.conversa.say(low_in_the_conversa(balance), notice=True)
        if state == "low":
            log.info("the credits of the model are running low")
            self._tell(low(balance), place)
