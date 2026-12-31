"""Notifications: what each person's devices are told while the conversa is not on their screen.

A person is told what the others did and nothing they did themselves, but for one thing: what came
of a file that they sent through an atalho (below).

- a message somebody else wrote;
- a lançamento somebody else recorded, edited, excluded or restored, with its name and amount.
  It says its day when that is not the day of the message, or of the tap, that did it, both on the
  casa's clock. When it comes from a message there is one notification for both, the lançamento's: a message
  that nheww is working on waits for what it comes to, up to WAIT, and then goes by itself. The
  lançamento it comes to later is told then, and takes its place on the screen;
- a reaction to a message of theirs, once for each person who reacts, whatever that person does with
  it afterwards. It waits for REGRET after its last change, so that one taken back at once is told
  to nobody, and one that was changed is told as it is then;
- that a message was deleted, without a sound, in the place of the notification that had its words,
  and only where that one may still be on the screen;
- once, on the next morning, a question that still holds up a lançamento. That one is for everyone,
  because anyone may answer;
- once, on the morning before, an expense that is expected (previstos.py) and that nobody confirmed. A
  nheww that was off that morning tells it on the day itself, and not later: the conversa and the
  Painel show what is late. That one is for everyone too;
- twice for each conferência, however it goes on and off: that it has questions, and that it is over. Those two are for everyone, whoever
  did it. The question of the next morning counts one that still asks as one thing;
- once for each relatório that comes (relatorios.py), with its name and how it begins. That one is for everyone too;
- the same of a fatura with something to pay (cartoes.py), unless somebody said that it was paid.

That the model's credits are running low or ran out is told to everyone too (credits.py), and that a cota
reached 80% or 100% of its limit, whoever spent it and also with the conversa on the screen, because
nothing in the conversa says it (cotas.py). Of nheww's
own words nothing else notifies: its answers, questions and notices follow from what a
person did, of which the others are told already.

**A file that came through an atalho** (messages.atalho) was sent from another app, by somebody who does
not see the conversa. When nheww is done with it, however much later, whoever sent it is told, once: the
lançamentos, in the words that the others get, and what nheww asks; or, with neither, what nheww said of it. When
nheww said nothing, nothing is told. All that is told to that person of the same file later, such as
the lançamento that somebody else's answer made of it, takes the place of that one on the screen. A question
that was answered by the time it would be told is not told: what came of the answer is.

**Nothing here can hold up or break what it tells of.** Nobody calls this module when something
happens. It reads the database after the fact, where what people were not told of yet has
`notified = 0`, and sends in tasks of its own.

**Once, or not at all.** What is told is marked first, and sent after that is written. A stop in
between loses the notification; none is ever sent twice. What was not marked yet is told after the
next start.

**Another kind of notification** (credits.py) calls `send` with a
`Notice`: it returns at once and never raises. Whoever calls it marks, before, in the database and
outside any open transaction, that it was told, if telling it again after a restart would be wrong.

What a notification says is made when it is sent, is encrypted for one browser, and is kept nowhere
nor written to any log.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from . import formats, metas
from .cartoes import Cartoes, Fatura
from .conferencias import Conferencia, all_waiting
from .conferencias import one as conferencia
from .confirming import take_due
from .cotas import Cota, Cotas
from .identity import DEVICE_DAYS
from .models import Device
from .previstos import Previsto, amount_said
from .push import ServerKey, Unreachable, check, encrypt, new_key, reader
from .questions import grouped
from .relatorios import Relatorios
from .showing import Showing
from .store import Store
from .text import amount_shown, day_in_words, fmt_cents, in_one_line, shortened

# A message that came through an atalho: its place, and who sent it.
Shared = tuple[int, int]

log = logging.getLogger(__name__)

# How long a message waits for what nheww makes of it. A call to the model takes some 3 seconds, and
# an ordinary lançamento two to four of them; a message that is not for nheww waits for one.
WAIT = timedelta(seconds=30)
# How long a reaction has to stay as it is before anybody is told of it.
REGRET = timedelta(seconds=8)
# What a push service does with one for a phone that is off: it keeps it this long. After that the
# conversa itself tells what is unread. nheww does not tell of anything older either.
KEPT = timedelta(days=1)
PAUSES = (10.0, 60.0)  # seconds, before trying again what was certainly not taken
IN_LINE = 50  # notifications that may wait for one device; more are dropped
REMIND_AT, REMIND_UNTIL = 10, 20  # hours of the casa's clock
LONGEST = 200  # characters

TOLD_ALONE = 2  # inbox.notified: the message was, and what it comes to is still to be told

GONE = (404, 410)  # the browser does not take them any more
NOT_TAKEN = (429, 503)

_DID = {
    "registrado": "Registrou",
    "atualizado": "Atualizou",
    "excluído": "Excluiu",
    "restaurado": "Restaurou",
}
DELETED = "Mensagem apagada"


@dataclass(frozen=True)
class Notice:
    """What a device shows. `place` is the item of the conversa a tap on it opens. One with the
    same `tag` as another takes its place on the screen. A device that had the conversa on its
    screen `at` that moment, or since, is not told, unless `anyway`. A `quiet` one makes no
    sound. `address`: what a tap opens when it is no item of the conversa."""

    title: str
    body: str
    at: datetime
    place: int | None = None
    tag: str | None = None
    quiet: bool = False
    address: str | None = None
    anyway: bool = False


class Post(Protocol):
    """PushServices.post."""

    def __call__(self, address: str, headers: Mapping[str, str], body: bytes) -> Awaitable[int]: ...


async def _never() -> bool:
    return False


class Notifications:
    """`held`: is nheww not reading at all now (Engine.held)? `contact` goes to push services. `wait`
    is there for the tests."""

    def __init__(
        self,
        store: Store,
        post: Post,
        contact: str,
        *,
        held: Callable[[], Awaitable[bool]] = _never,
        wait: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._store, self._db, self._post, self._held = store, store.db, post, held
        self._now, self._wait = store.db.clock, wait
        self.showing = Showing(self._now)
        self._db.run("INSERT OR IGNORE INTO push_key (id, private) VALUES (1, ?1)", new_key())
        self._key = ServerKey(self._db.value("SELECT private FROM push_key"), contact)
        self._sending: set[asyncio.Task] = set()
        # One line for each device, so that its notifications arrive in order and a push service
        # that hangs holds up nobody else.
        self._lines: dict[int, asyncio.Lock] = {}
        self._in_line: dict[int, int] = {}
        self._ended = False
        self._cotas = Cotas(store)
        self._cartoes = Cartoes(store)
        self._relatorios = Relatorios(store)
        # The ledger and the day at the last look at the cotas: with the same two they are as they were.
        self._weighed: tuple[int, date] | None = None

    # --- a device turns them on and off ----------------------------------------------------------

    @property
    def public_key(self) -> str:
        return self._key.public

    def turn_on(self, device: Device, address: str, p256dh: str, auth: str) -> bool:
        """-> False if they were on, for this same address. Raises push.Unusable."""
        check(address)
        reader(p256dh, auth)
        with self._db.transaction():
            known = self._db.value(
                "SELECT address FROM push_subscriptions WHERE device_id = ?1", device.id
            )
            # A browser where somebody else was logged in before: theirs do not come here any more.
            self._db.run("DELETE FROM push_subscriptions WHERE address = ?1", address)
            self._db.run(
                "INSERT OR REPLACE INTO push_subscriptions (device_id, address, p256dh, auth)"
                " VALUES (?1, ?2, ?3, ?4)",
                device.id,
                address,
                p256dh,
                auth,
            )
        if known == address:
            return False
        # The person sees at once that they arrive, also with the conversa on the screen.
        self._hand_over(
            device.id,
            Notice(
                "nheww", "As notificações estão ativas neste aparelho.", self._now(), anyway=True
            ),
        )
        return True

    def turn_off(self, device: Device) -> None:
        self._db.run("DELETE FROM push_subscriptions WHERE device_id = ?1", device.id)

    # --- sending ---------------------------------------------------------------------------------

    def send(
        self, notice: Notice, *, to: Collection[int] | None = None, but: int | None = None
    ) -> None:
        """Tell the people `to`, or everyone, `but` one: whoever did it. Returns at once, whatever
        becomes of it, and never raises."""
        try:
            devices = self._db.rows(
                "SELECT d.id, d.user_id FROM push_subscriptions s JOIN devices d ON d.id = s.device_id"
                " WHERE d.last_used_at > ?1 ORDER BY d.id",
                self._now() - timedelta(days=DEVICE_DAYS),
            )
            for device in devices:
                if device["user_id"] != but and (to is None or device["user_id"] in to):
                    self._hand_over(device["id"], notice)
        except Exception as exc:
            log.error("could not send a notification: %s", type(exc).__name__)

    def _hand_over(self, device: int, notice: Notice) -> None:
        if self._in_line.get(device, 0) >= IN_LINE:
            log.warning("too many notifications wait for device %s: one was dropped", device)
            return
        self._in_line[device] = self._in_line.get(device, 0) + 1
        task = asyncio.create_task(self._in_turn(device, notice))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    async def _in_turn(self, device: int, notice: Notice) -> None:
        """Never raises. What goes wrong is told without what the notification says or where it
        goes, and an error can carry either: its text is left out."""
        try:
            async with self._lines.setdefault(device, asyncio.Lock()):
                await self._deliver(device, notice)
        except Exception as exc:
            log.warning("a notification for device %s was lost: %s", device, type(exc).__name__)
        finally:
            self._in_line[device] -= 1
            if not self._in_line[device]:
                del self._in_line[device]
                self._lines.pop(device, None)

    async def _deliver(self, device: int, notice: Notice) -> None:
        text = json.dumps(
            {
                "title": notice.title,
                "body": notice.body,
                "place": notice.place,
                "tag": notice.tag,
                "quiet": notice.quiet,
                "address": notice.address,
            },
            ensure_ascii=False,
        ).encode()
        for pause in (0.0, *PAUSES):
            if pause:
                await self._wait(pause)
            # As it is by now: turned off, disconnected, or with the conversa on its screen.
            to = self._db.row(
                "SELECT address, p256dh, auth FROM push_subscriptions WHERE device_id = ?1", device
            )
            if to is None or (not notice.anyway and self.showing.has_seen(device, notice.at)):
                return
            if not notice.quiet and self._deleted(notice.place):
                return
            headers = {
                "Authorization": self._key.authorization(to["address"], self._now()),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(int(KEPT.total_seconds())),
                "Urgency": "high",  # people write to each other; "normal" may wait for a phone at rest
            }
            try:
                status = await self._post(
                    to["address"], headers, encrypt(text, to["p256dh"], to["auth"])
                )
            except Unreachable:
                continue
            if status in GONE:
                self._db.run(
                    "DELETE FROM push_subscriptions WHERE device_id = ?1 AND address = ?2",
                    device,
                    to["address"],
                )
                log.info("device %s takes no notifications any more", device)
                return
            if status not in NOT_TAKEN:
                if not 200 <= status < 300:
                    log.warning("a push service answered %s for device %s", status, device)
                return
        log.warning("no push service took a notification for device %s", device)

    def _deleted(self, place: int | None) -> bool:
        return bool(self._db.value("SELECT deleted_at FROM messages WHERE id = ?1", place))

    async def idle(self) -> None:
        """Until everything that was to be sent has been, or was given up."""
        while self._sending:
            tasks = list(self._sending)
            await asyncio.gather(*tasks, return_exceptions=True)
            self._sending.difference_update(tasks)

    async def stop(self, grace: float) -> None:
        """nheww is stopping: what is on its way has `grace` seconds, and is lost after them."""
        if tasks := set(self._sending):
            _, late = await asyncio.wait(tasks, timeout=grace)
            for task in late:
                task.cancel()
            await asyncio.gather(*late, return_exceptions=True)

    # --- what people did -------------------------------------------------------------------------

    async def run(self) -> None:
        """Look whenever something happened, for as long as the program runs."""
        try:
            while True:
                try:
                    seconds = await self.look()
                except Exception:
                    log.exception("could not look for what to notify of")
                    seconds = 60.0
                # Nothing is missed in between: after it reads the database, `look` awaits only the
                # store, which never gives way to another task.
                await self._store.news.wait(seconds)
        finally:
            self._ended = True

    async def stopped(self) -> bool:
        return self._ended

    async def look(self) -> float:
        """Tell what people were not told of yet. -> seconds until something that waits is due."""
        now, held = self._now(), await self._held()
        due = now + timedelta(hours=1)
        weighed = (self._db.ledger, now.astimezone(self._db.tz).date())
        Did = list[dict[str, Any]]
        found: list[tuple[dict[str, Any], Did, Did]] = []
        with self._db.transaction():
            # First, because `notified` still says whether whoever sent it was told, too.
            recalled = self._db.rows(
                "SELECT i.received_at AS at, i.finished_at, i.notified, i.user_id,"
                " u.name AS person, i.message_id AS place, m.atalho FROM inbox i"
                " JOIN users u ON u.id = i.user_id JOIN messages m ON m.id = i.message_id"
                " WHERE i.recall = 1 ORDER BY i.id"
            )
            self._db.run("UPDATE inbox SET recall = 0 WHERE recall = 1")
            for row in self._db.rows(
                "SELECT i.id, i.status, i.notified, i.user_id, i.thread_id, i.received_at, i.finished_at,"
                " u.name AS person, m.id AS place, m.kind, m.text, m.atalho FROM inbox i"
                " JOIN users u ON u.id = i.user_id LEFT JOIN messages m ON m.id = i.message_id"
                " WHERE i.notified <> 1 ORDER BY i.id"
            ):
                alone = row["notified"] == TOLD_ALONE
                changes: list[dict[str, Any]] = []
                savings: list[dict[str, Any]] = []
                if row["status"] == "queued":
                    if row["kind"] == "button" or alone:
                        continue  # a tap is no message: only what it comes to is told
                    if not held and now < row["received_at"] + WAIT:
                        due = min(due, row["received_at"] + WAIT)
                        continue
                else:
                    which = "h.thread_id = ?1 AND h.at BETWEEN ?2 AND ?3"
                    args = (row["thread_id"], row["received_at"], row["finished_at"])
                    changes = self._take_changes(which, *args)
                    savings = self._take_savings(which, *args)
                told = TOLD_ALONE if row["status"] == "queued" else 1
                self._db.run("UPDATE inbox SET notified = ?2 WHERE id = ?1", row["id"], told)
                if changes or savings or not alone or row["atalho"]:
                    found.append((dict(row), changes, savings))
            for change in self._take_changes("h.thread_id IS NULL"):  # by hand, in the app
                found.append((change, [change], []))
            for change in self._take_savings("h.thread_id IS NULL"):
                found.append((change, [], [change]))
            reactions = []
            for row in self._db.rows(
                "SELECT r.id, r.emoji, r.at, u.name AS person, m.id AS place, m.text,"
                " m.user_id AS writer FROM reactions r JOIN users u ON u.id = r.user_id"
                " JOIN messages m ON m.id = r.message_id"
                " WHERE r.notified = 0 AND r.emoji IS NOT NULL ORDER BY r.id"
            ):
                if now < row["at"] + REGRET:
                    due = min(due, row["at"] + REGRET)
                    continue
                self._db.run("UPDATE reactions SET notified = 1 WHERE id = ?1", row["id"])
                reactions.append(row)
            asks = self._take_conferencias()
            relatorios = self._relatorios.take_told()
            # What a month begins with, such as its parcelas, is not told in the night.
            crossed, morning = [], _first_morning(now.astimezone(self._db.tz))
            if now < morning:
                due = min(due, morning)
            elif weighed != self._weighed:
                crossed = self._cotas.crossed()
        if now >= morning:
            self._weighed = weighed  # not before all of it is written
        for event, changes, savings in found:
            at = event.get("at") or event["finished_at" if changes or savings else "received_at"]
            alone = event.get("notified") == TOLD_ALONE
            if not changes and not savings:
                notice = None if alone else await self._of_message(event, at)
            else:
                notice = await self._of_entries(event, changes, at) if changes else None
                if savings:
                    notice = self._with_savings(notice, event, savings, at)
            if event.get("atalho") and event["status"] != "queued":
                came = self._of_shared(event, notice if changes or savings else None)
                if came and now - came.at < KEPT:
                    self.send(came, to=[event["user_id"]])
            if notice and alone:  # in the place of its words
                notice = replace(notice, tag=_tag_of(event["place"]))
            if notice and now - at < KEPT:
                about = self._shared_by({change["transaction_id"] for change in changes})
                self._tell(notice, about, but=event["user_id"])
        for row in recalled:
            place = row["place"]
            gone = Notice(row["person"], DELETED, row["at"], place, _tag_of(place), quiet=True)
            if now - gone.at < KEPT:
                self.send(gone, but=row["user_id"])
            if self._told_what_came(row) and now - row["finished_at"] < KEPT:
                self.send(replace(gone, title="nheww", at=row["finished_at"]), to=[row["user_id"]])
        for row in reactions:
            if now - row["at"] < KEPT:
                self.send(await self._of_reaction(row), to=[row["writer"]])
        for notice in asks:
            if now - notice.at < KEPT:
                self.send(notice)
        for one in relatorios:
            name, _, text = one["text"].partition("\n")
            body = shortened(f"{in_one_line(name)}: {in_one_line(text)}", LONGEST)
            if now - one["at"] < KEPT:
                self.send(Notice("nheww", body, one["at"], one["place"]))
        for cota, at in crossed:
            self.send(_of_cota(cota, at, now))
        return max(0.1, (due - now).total_seconds())

    def _take_conferencias(self) -> list[Notice]:
        """That one has questions, or is over: each once, marked as told."""
        found = []
        for row in self._db.rows(
            "SELECT id, step = 'finished' AS over, asked_at, ended_at FROM conferencias WHERE"
            " (told < 2 AND step = 'finished') OR (told = 0 AND step = 'asking' AND asked_at IS NOT NULL)"
        ):
            one = conferencia(self._db, row["id"])
            count = len(grouped(all_waiting(self._db, row["id"])))
            if not row["over"] and not count and not one.absent:
                continue  # all was answered before; an extrato that joins may bring more
            self._db.run(
                "UPDATE conferencias SET told = ?2 WHERE id = ?1",
                row["id"],
                2 if row["over"] else 1,
            )
            found.append(
                Notice(
                    "nheww",
                    _over(one)
                    if row["over"]
                    else f"Conferi {_extratos(one)} e tenho {_questions(count)} para vocês."
                    if count
                    else _not_there(one),
                    row["ended_at"] if row["over"] else row["asked_at"],
                    one.place,
                    f"conferencia-{one.id}",
                )
            )
        return found

    def _take_changes(self, which: str, *args: Any) -> list[dict[str, Any]]:
        """What was done to lançamentos and nobody was told of, marked as told."""
        changes = [
            dict(row)
            for row in self._db.rows(
                # What was done to a whole purchase is told of by the first of its parcelas.
                "SELECT h.id, h.done, h.user_id, h.at, u.name AS person,"
                " h.purchase_id IS NOT NULL AS whole, COALESCE(h.transaction_id,"
                " (SELECT id FROM transactions WHERE purchase_id = h.purchase_id"
                " ORDER BY parcela LIMIT 1)) AS transaction_id"
                " FROM entry_changes h LEFT JOIN users u ON u.id = h.user_id"
                f" WHERE h.notified = 0 AND {which} ORDER BY h.id",
                *args,
            )
        ]
        for change in changes:
            self._db.run("UPDATE entry_changes SET notified = 1 WHERE id = ?1", change["id"])
        return changes

    def _take_savings(self, which: str, *args: Any) -> list[dict[str, Any]]:
        """Likewise of what was put into metas or taken out."""
        changes = [
            dict(row)
            for row in self._db.rows(
                "SELECT h.id, h.saving_id, h.done, h.user_id, h.at, u.name AS person FROM saving_changes h"
                f" LEFT JOIN users u ON u.id = h.user_id WHERE h.notified = 0 AND {which} ORDER BY h.id",
                *args,
            )
        ]
        for change in changes:
            self._db.run("UPDATE saving_changes SET notified = 1 WHERE id = ?1", change["id"])
        return changes

    def _with_savings(
        self,
        notice: Notice | None,
        event: Mapping[str, Any],
        changes: Sequence[Mapping[str, Any]],
        at: datetime,
    ) -> Notice:
        """Of one message, all of it in one notification: after the lançamentos, if it had any."""
        done: dict[int, Any] = {}
        for change in changes:
            if done.get(change["saving_id"]) != "registrado":
                done[change["saving_id"]] = change["done"]
        day = event.get("received_at", at).astimezone(self._store.tz).date()
        told = []
        for number, did in done.items():
            one = metas.saving(self._db, number)
            full = did == "registrado" and metas.reached_by(self._db, one)
            told.append(metas.told_as(one, did, event["person"], day, full))
        first = metas.saving(self._db, next(iter(done)))
        if notice is not None:
            return replace(notice, body="; ".join([notice.body, *told]), tag=None)
        tag = f"meta-{first.id}" if len(done) == 1 else None
        return Notice(event["person"] or "nheww", "; ".join(told), at, first.place, tag)

    async def _of_message(self, event: Mapping[str, Any], at: datetime) -> Notice | None:
        if event["kind"] not in ("text", "media") or self._deleted(event["place"]):
            return None
        body = shortened(event["text"] or "", LONGEST)
        if not body:
            files = await self._store.attachments(event["place"])
            sent = [formats.one(file["kind"], file["format"]) for file in files]
            body = f"Enviou {sent[0] if len(sent) == 1 else f'{len(sent)} arquivos'}"
        return Notice(event["person"], body, at, event["place"], _tag_of(event["place"]))

    # --- what came of a file, for whoever sent it through an atalho ------------------------------

    def _of_shared(self, event: Mapping[str, Any], done: Notice | None) -> Notice | None:
        """`done`: what the others are told of the lançamentos it came to."""
        asked = self._db.rows(
            # An earlier question of the same subject is of another message, and so is one that replies to one.
            "SELECT q.text, q.status = 'open' AND COALESCE(p.status, 'open') = 'open' AS waits"
            " FROM questions q JOIN messages m ON m.id = q.message_id"
            " LEFT JOIN pending_entries p ON p.id = q.pending_id"
            " WHERE (m.reply_to = ?1 OR (m.reply_to IS NULL AND q.thread_id = ?2))"
            " AND q.asked_at >= ?3 ORDER BY q.id",
            event["place"],
            event["thread_id"],
            event["finished_at"],
        )
        question = " ".join(in_one_line(one["text"]) for one in asked if one["waits"])
        body = done.body if done else ""
        if question:
            both = f"{body}. {question}"
            body = both if body and len(both) <= LONGEST else question
        elif not body and not asked:
            body = self._said_of(event)
        if not done and not question and (of := self._into_conferencia(event)) is not None:
            return of
        if not re.search(r"\w", body):
            return None
        place = event["place"]
        return Notice(
            "nheww", shortened(body, LONGEST), event["finished_at"], place, _tag_of(place)
        )

    def _into_conferencia(self, event: Mapping[str, Any]) -> Notice | None:
        """One notification for a conferência, however many files somebody shares into it: each takes the place of the one before,
        and only the first one rings."""
        its = (
            "SELECT m.id, m.user_id, m.atalho, x.conferencia_id FROM messages m JOIN attachments a ON a.message_id = m.id"
            " JOIN (SELECT attachment_id, conferencia_id FROM extratos UNION SELECT attachment_id, conferencia_id FROM readings) x"
            " ON x.attachment_id = a.id"
        )
        row = self._db.row(
            f"WITH its AS ({its}) SELECT f.id, f.message_id, line.text, EXISTS (SELECT 1 FROM its o"
            " WHERE o.conferencia_id = f.id AND o.user_id = this.user_id AND o.atalho IS NOT NULL AND o.id < this.id) AS again"
            " FROM its this JOIN conferencias f ON f.id = this.conferencia_id AND f.undone_at IS NULL JOIN messages line ON line.id = f.message_id"
            " WHERE this.id = ?1 LIMIT 1",
            event["place"],
        )
        if row is None:
            return None
        body = shortened(in_one_line(row["text"]), LONGEST)
        place, tag = row["message_id"], f"conferencia-{row['id']}"
        return Notice("nheww", body, event["finished_at"], place, tag, quiet=bool(row["again"]))

    def _said_of(self, event: Mapping[str, Any]) -> str:
        """What nheww answered to a message when it was done with it, which is written as the event
        ends (Engine._ending). That it has no credits was said before that, and is no answer."""
        said = self._db.value(
            "SELECT text FROM messages WHERE reply_to = ?1 AND direction = 'out'"
            " AND kind IN ('text', 'notice') AND thread_id IS ?2 AND created_at >= ?3"
            " ORDER BY kind = 'text' DESC, id LIMIT 1",
            event["place"],
            event["thread_id"],
            event["finished_at"],
        )
        return in_one_line(said or "")

    def _told_what_came(self, event: Mapping[str, Any]) -> bool:
        """Of a message that is deleted by now: was whoever sent it told, and of no lançamento? Those stay
        in the ledger, and so does what was told of them."""
        if not event["atalho"] or event["notified"] != 1:
            return False
        return bool(
            self._db.value(
                "SELECT EXISTS (SELECT 1 FROM messages WHERE reply_to = ?1 AND direction = 'out'"
                " AND kind IN ('text', 'notice', 'question') AND created_at >= ?2)"
                " AND NOT EXISTS (SELECT 1 FROM transactions t JOIN attachments a"
                " ON a.id = t.attachment_id WHERE a.message_id = ?1)",
                event["place"],
                event["finished_at"],
            )
        )

    def _shared_by(self, entries: Collection[int]) -> Shared | None:
        """The one message through an atalho that all of these lançamentos came from: the one with their
        receipt, or else the only one of the subject in which they were recorded."""
        if not entries:
            return None
        found = set()
        for number in entries:
            entry = self._db.row(
                "SELECT t.attachment_id, m.id AS place, m.user_id, m.atalho, (SELECT h.thread_id"
                " FROM entry_changes h WHERE h.done = 'registrado' AND (h.transaction_id = t.id"
                " OR h.purchase_id = t.purchase_id) ORDER BY h.id LIMIT 1) AS thread_id"
                " FROM transactions t LEFT JOIN attachments a ON a.id = t.attachment_id"
                " LEFT JOIN messages m ON m.id = a.message_id WHERE t.id = ?1",
                number,
            )
            if entry is None:
                return None
            if entry["attachment_id"] is None:
                found.add(self._shared_in(entry["thread_id"]))
            else:
                found.add((entry["place"], entry["user_id"]) if entry["atalho"] else None)
        return found.pop() if len(found) == 1 else None

    def _shared_in(self, thread_id: int | None) -> Shared | None:
        rows = self._db.rows(
            "SELECT id, user_id FROM messages WHERE thread_id = ?1 AND atalho IS NOT NULL LIMIT 2",
            thread_id,
        )
        return (rows[0]["id"], rows[0]["user_id"]) if len(rows) == 1 else None

    def _tell(self, notice: Notice, about: Shared | None, *, but: int | None = None) -> None:
        """Tell everyone `but` whoever did it. For the person who sent through an atalho the file it is
        `about`, it takes the place of what they were told of that file."""
        if about is None:
            return self.send(notice, but=but)
        place, sender = about
        others = [row["id"] for row in self._db.rows("SELECT id FROM users") if row["id"] != sender]
        self.send(notice, to=others, but=but)
        self.send(replace(notice, tag=_tag_of(place)), to=[sender], but=but)

    async def _of_reaction(self, row: Mapping[str, Any]) -> Notice:
        if said := shortened(row["text"] or "", 100):
            to = f"a “{said}”"
        else:
            files = await self._store.attachments(row["place"])
            to = (
                formats.to_yours(files[0]["kind"], files[0]["format"])
                if len(files) == 1
                else f"aos seus {len(files)} arquivos"
            )
        return Notice(row["person"], f"Reagiu com {row['emoji']} {to}", row["at"], row["place"])

    async def _of_entries(
        self, event: Mapping[str, Any], changes: Sequence[Mapping[str, Any]], at: datetime
    ) -> Notice | None:
        """One notification for all that came of one message, or was done with one tap."""
        done: dict[int, str] = {}
        for change in changes:  # recorded and then completed: it was recorded
            if done.get(change["transaction_id"]) != "registrado":
                done[change["transaction_id"]] = change["done"]
        whole = {change["transaction_id"] for change in changes if change["whole"]}
        entries = [
            await self._store.get_transaction(number, whole=number in whole) for number in done
        ]
        # When it was written, not when nheww was done with it: midnight may be in between.
        day = event.get("received_at", at).astimezone(self._store.tz).date()
        named = [_named(entry, day) for entry in entries if entry is not None]
        if not named:
            return None
        did = _DID[done[changes[0]["transaction_id"]]] if len(set(done.values())) == 1 else "Salvou"
        if len(named) == 1:
            body = f"{did} {named[0]}"
        else:
            more = f"; e mais {len(named) - 3}" if len(named) > 3 else ""
            body = f"{did} {len(named)} lançamentos: {'; '.join(named[:3])}{more}"
        return Notice(
            event["person"] or "nheww",
            body,
            at,
            self._line_of(done),
            f"lancamento-{changes[0]['transaction_id']}" if len(named) == 1 else None,
        )

    def _line_of(self, numbers: Collection[int]) -> int | None:
        """The place of the newest line of a lançamento in the conversa, or of the purchase it is a
        parcela of; of several, the first."""
        return self._db.value(
            "SELECT min(place) FROM (SELECT max(m.id) AS place FROM messages m"
            " JOIN transactions t ON t.id = m.transaction_id"
            " LEFT JOIN pending_entries p ON p.message_id = m.id"
            " WHERE (t.id IN (SELECT value FROM json_each(?1)) OR t.purchase_id IN (SELECT purchase_id"
            " FROM transactions WHERE id IN (SELECT value FROM json_each(?1))))"
            " AND (m.kind = 'entry' OR p.id IS NOT NULL) GROUP BY COALESCE(-t.purchase_id, t.id))",
            json.dumps(list(numbers)),
        )

    # --- the morning after -----------------------------------------------------------------------

    def remind(self, now: datetime) -> datetime:
        """Remind everyone, once, of the questions of the days before that nobody answered, and of
        the expenses and the faturas that are due (the scheduler calls this). `now` is on the casa's clock. -> when
        to look again.

        A nheww that was not running at that hour does it when it starts, if that is not at night."""
        today = now.replace(hour=REMIND_AT, minute=0, second=0, microsecond=0)
        if now < today:
            return today
        if now.hour < REMIND_UNTIL:
            with self._db.transaction():
                waiting = self._db.rows(
                    "SELECT q.id, q.text, p.draft, p.message_id, p.thread_id FROM questions q"
                    " JOIN pending_entries p ON p.id = q.pending_id AND p.status = 'open'"
                    " WHERE q.status = 'open' AND q.reminded = 0 AND q.asked_at < ?1 ORDER BY q.id",
                    today.replace(hour=0),
                )
                for question in waiting:
                    self._db.run("UPDATE questions SET reminded = 1 WHERE id = ?1", question["id"])
                asks = self._db.row(
                    "UPDATE conferencias SET reminded = 1 WHERE step = 'asking' AND reminded = 0"
                    " AND asked_at < ?1 RETURNING id, message_id",
                    today.replace(hour=0),
                )
            left = len(grouped(all_waiting(self._db, asks["id"]))) if asks else 0
            absent = conferencia(self._db, asks["id"]) if asks and not left else None
            if left or (absent and absent.absent):
                self.send(_reminder_with(len(waiting), left, absent, asks["message_id"], now))
            elif waiting:
                files = {self._shared_in(question["thread_id"]) for question in waiting}
                about = files.pop() if len(files) == 1 else None  # all of one file
                self._tell(_reminder(waiting, now), about)
            due = take_due(self._store, now.date())
            for day in sorted({one.day for one in due}):
                self.send(_due([one for one in due if one.day == day], now))
            faturas = self._cartoes.take_due(now.date())
            for day in sorted({one.due for one in faturas}):
                self.send(_of_faturas([one for one in faturas if one.due == day], now))
        return today + timedelta(days=1)


def _first_morning(now: datetime) -> datetime:
    """Of the month, on the casa's clock."""
    return now.replace(day=1, hour=REMIND_AT, minute=0, second=0, microsecond=0)


def _of_cota(cota: Cota, threshold: int, now: datetime) -> Notice:
    name = f"A {shortened(cota.terms.called, 108)}"
    limit, used = f"R$ {fmt_cents(cota.limit)}", f"R$ {fmt_cents(cota.spent)}"
    if threshold < 100:
        body = f"{name} está perto do limite: restam R$ {fmt_cents(cota.left)} de {limit}."
    elif cota.left:
        body = f"{name} passou do limite: {used} de {limit}."
    else:
        body = f"{name} acabou: {used} de {limit}."
    tag = f"cota-{cota.terms.id}"
    return Notice("nheww", body, now, tag=tag, address="#/painel", anyway=True)


def _tag_of(place: int) -> str:
    return f"mensagem-{place}"


def _named(entry: Mapping[str, Any], told_on: date) -> str:
    """With its day, when that is not the one it was `told_on`. A notification may be read on the next
    day, so it never says "ontem"."""
    sign = "+" if entry["kind"] == "income" else ""  # as on its line
    named = f"{shortened(entry['counterparty'], 60)}, {sign}{amount_shown(entry)}"
    day = date.fromisoformat(entry["date"])
    return named if day == told_on else f"{named}, de {day_in_words(day, told_on)}"


def _due(expected: Sequence[Previsto], now: datetime) -> Notice:
    """Of one day, which is today or tomorrow."""
    first = expected[0]
    when = "hoje" if first.day == now.date() else "amanhã"
    if len(expected) == 1:
        body = f"{first.name} vence {when}: {amount_said(first)}."
    else:
        each = "; ".join(f"{one.name}, {amount_said(one)}" for one in expected)
        body = shortened(f"Vencem {when}: {each}.", LONGEST)
    return Notice("nheww", body, now, first.place, f"previstos-{first.day}")


def _of_faturas(due: Sequence[Fatura], now: datetime) -> Notice:
    """Of one day, which is today or tomorrow. Unless the bank's fatura was sent, it may have charged what nobody told nheww of."""
    first = due[0]
    when = "hoje" if first.due == now.date() else "amanhã"
    if len(due) == 1:
        left = f"R$ {fmt_cents(first.left)}"
        owed = f"ainda faltam {left}" if first.paid else f"são {left}"
        body = f"{first.cartao.name}: a fatura vence {when}. Pelo que está registrado, {owed}."
        if first.is_the_banks:
            owed = f"Ainda faltam {left}" if first.paid else f"O total é {left}"
            body = f"{first.cartao.name}: a fatura vence {when}. {owed}."
    elif all(one.is_the_banks for one in due):
        each = "; ".join(f"{one.cartao.name}, R$ {fmt_cents(one.left)}" for one in due)
        body = f"Faturas que vencem {when}: {each}."
    else:
        each = "; ".join(f"{one.cartao.name}, R$ {fmt_cents(one.left)}" for one in due)
        body = f"Faturas que vencem {when}, pelo que está registrado: {each}."
    # Of several, the Painel has them all.
    address = f"#/painel/fatura/{first.cartao.id}-{first.month}" if len(due) == 1 else "#/painel"
    tag = f"faturas-{first.due}"
    return Notice("nheww", shortened(body, LONGEST), now, tag=tag, address=address)


def _questions(count: int) -> str:
    return "1 pergunta" if count == 1 else f"{count} perguntas"


def _extratos(one: Conferencia) -> str:
    faturas = sum(each.fatura is not None for each in one.extratos)
    if not faturas:
        return "o extrato" if len(one.extratos) == 1 else "os extratos"
    if faturas == len(one.extratos):
        return "a fatura" if faturas == 1 else "as faturas"
    return "os extratos e as faturas"


def _over(one: Conferencia) -> str:
    left = one.came["waits"]
    done = one.count - left
    of = _extratos(one).replace(" e as ", " e das ")
    if not done:
        said = f"A conferência d{of} terminou."
    else:
        count = "1 movimentação conferida" if done == 1 else f"{done} movimentações conferidas"
        said = f"A conferência d{of} terminou, com {count}."
    left += one.not_come
    if left:
        said += f" {'1 ficou' if left == 1 else f'{left} ficaram'} por responder."
    return said


def _absent(one: Conferencia, verb: tuple[str, str]) -> str:
    return f"1 lançamento {verb[0]}" if one.absent == 1 else f"{one.absent} lançamentos {verb[1]}"


def _not_there(one: Conferencia) -> str:
    """All that it asks is what to do with what the extratos do not have."""
    of = _extratos(one)
    there = {"o extrato": "nele", "a fatura": "nela", "as faturas": "nelas"}.get(of, "neles")
    return f"Conferi {of}. {_absent(one, ('de vocês não está', 'de vocês não estão'))} {there}."


def _reminder_with(
    waiting: int, left: int, absent: Conferencia | None, place: int, now: datetime
) -> Notice:
    """Of a conferência that asks, which is one thing however much it asks, and of what else waits. `absent`: one that has nothing left but what its extratos do not have."""
    if waiting:
        others = "1 lançamento" if waiting == 1 else f"{waiting} lançamentos"
        body = f"{others} e a conferência de extratos ainda esperam uma resposta."
    elif absent:
        within = {"o": "no", "os": "nos", "a": "na", "as": "nas"}
        where = " ".join(within.get(word, word) for word in _extratos(absent).split())
        body = f"Falta dizer o que fazer com {_absent(absent, ('que não está', 'que não estão'))} {where}."
    else:
        body = f"A conferência de extratos ainda tem {_questions(left)} sem resposta."
    return Notice("nheww", body, now, place, "pergunta")


def _reminder(waiting: Sequence[Mapping[str, Any]], now: datetime) -> Notice:
    first = waiting[0]
    if len(waiting) > 1:
        body = f"{len(waiting)} lançamentos ainda esperam uma resposta para eu registrar."
    else:
        draft = first["draft"]
        known = [draft.get("counterparty") or draft.get("description")]
        known.append(amount_shown(draft) if draft.get("amount") is not None else None)
        about = ", ".join(part for part in known if part)
        question = in_one_line(first["text"])
        start = f"Ainda não registrei {about}." if about else "Ainda não registrei um lançamento."
        body = shortened(f"{start} {question}", LONGEST)
    return Notice("nheww", body, now, first["message_id"], "pergunta")
