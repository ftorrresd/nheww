"""How a file becomes an extrato, or a fatura, whatever kind of file it is: read apart from the messages, a part at a time.

**From a file to its lines.** What perception.py finds in it is kept line by line (`reading_lines`), without what is of nobody else's
business. A photo is read once more, every line of it.

**From lines to movimentos.** Of a table the model says what the columns are, and the program reads the rows (columns.py). Whatever that
does not tell, and every other file, the model reads as lines, a part at a time (linereading.py). A line gets its outcome once, in the same
transaction as the others of its movimento: after a stop it goes on from the first that has none, and none is read into two.

**The sum decides.** Opening balance and movimentos have to come to the closing one. When they do not, all of it is read a second time,
with more thought, and the better of the two counts. If that is still wrong the extrato goes in all the same, and the page says by how much: a person decides.

**What waits for a person** is not read past what it takes: whether it is an extrato is asked first, and which conta it is of, or whether to
register it, while it is being read. The file is not sent again. What was not read, for whatever reason, is told with the extrato (`missed`).

**A fatura** is read the same way, with its own questions to the model (linereading.py, columns.py), and cardfile.py makes of its lines what is
different about one. Whose it is, is a cartão.

Nothing after this knows what kind of file it was: `Conferencias.put_in` takes an `Extrato`.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import date, timedelta
from itertools import groupby, product
from sqlite3 import Row as DbRow
from typing import Any, Protocol

from . import banks, cardfile, cardwords, columns, faturas, leaving, paying, places, printed
from .cartoes import Cartoes
from .comparing import off
from .conferencias import Conferencias, Gone
from .contas import Contas, is_in
from .documents import LIMITS, MAX_SCANNED, Content
from .extrato import Extrato, Movimento
from .files import Files
from .formats import FORMATS, Format
from .linereading import Found, Read, Row, Said, next_part, read_part
from .llm import LLM
from .models import Attachment
from .one_call import Spent
from .perception import PerceptionError, ReadBefore, perceive, read_lines
from .places import Place
from .printed import Year
from .recognising import Proposed, hidden, hidden_in_cells, made_in, without_numbers
from .store import Store
from .text import fmt_cents

log = logging.getLogger(__name__)

HARD_PARTS = 8  # a second reading of up to so many parts is thought about for long, which takes a minute each
DUE_AFTER = timedelta(days=8)  # about how long after it closes a fatura is due
QUOTED = 30  # lines quoted under one reason

NOTHING_READ = (
    "❌ Não consegui ler as movimentações deste extrato. Envie de novo ou, se o banco tiver, em OFX, "
    "por favor."
)
NOTHING_IN_IT = "⚠️ Não achei nenhuma movimentação neste extrato."
NO_FATURA_READ = "❌ Não consegui ler as movimentações desta fatura. Envie de novo ou, se o banco tiver, em outro formato, por favor."
NOTHING_ON_IT = "⚠️ Não achei nenhuma movimentação nesta fatura."


class Asked(Protocol):
    """Asks the model something, and accounts for what it cost. Raises OutOfCredits, or NoAnswer."""

    async def __call__[T](
        self, name: str, attachment: int, call: Callable[[Spent], Awaitable[T]]
    ) -> T: ...


class NoAnswer(Exception):
    """The model could not be asked."""


class Settled(Exception):
    """Somebody else answered first."""


class Readings:
    def __init__(self, store: Store, files: Files) -> None:
        self._store, self._db, self._files = store, store.db, files
        self._kept = Conferencias(store)

    # --- what comes in ----------------------------------------------------------------------------------------

    def take(
        self,
        attachment: int,
        *,
        person: int,
        reply_to: int,
        may_be: Sequence[int],
        proposed: Proposed,
        sure: bool = True,
        called: str = "",
        leave_out: str = "",
        extrato: Extrato | None = None,
    ) -> None:
        """A file that is an extrato, or that a person is asked about, goes into the conferência there is, or opens one. `may_be`: the contas it can be
        of, or the cartões when `proposed` is one; none, and people are offered to register that one. `extrato`: when no model is needed to read it."""
        with self._db.transaction():
            number = self._kept.open(person=person, reply_to=reply_to)
            reading = self._db.value(
                "INSERT INTO readings (attachment_id, conferencia_id, sure, conta_id, may_be, called, leave_out, extrato, proposed, left_out, cartao_id)"
                " VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11) RETURNING id",
                attachment,
                number,
                sure,
                may_be[0] if len(may_be) == 1 and proposed.of == "conta" else None,
                [] if len(may_be) == 1 else list(may_be),
                called,
                leave_out,
                extrato and extrato.kept(),
                asdict(proposed),
                [] if extrato is not None and not leave_out else None,
                may_be[0] if len(may_be) == 1 and proposed.of == "cartao" else None,
            )
            if extrato is not None:
                self._put_in(reading)
            self._kept.say_anew(number)

    # --- what a person says of it --------------------------------------------------------------------------------

    def is_one(self, number: int) -> None:
        """It is an extrato. Raises Gone."""
        with self._db.transaction():
            self._row(number)
            self._db.run("UPDATE readings SET sure = 1 WHERE id = ?1", number)
            self._changed(number)

    def is_none(self, number: int) -> int:
        """It is no extrato: it is read as any other file. -> whose message it came in. Raises Gone, and Settled."""
        with self._db.transaction():
            row = self._row(number)
            if row["sure"]:
                raise Settled
            self._store.take_for(row["attachment_id"], "other")
            what = "uma fatura" if _is_fatura(row) else "um extrato"
            self._kept.leave_reading(number, f"✅ Certo, não é {what}.")
            return self._store.work_again(row["attachment_id"])

    def is_of(self, number: int, conta: int | None) -> None:
        """It is of this conta, or this cartão when it is a fatura, or, with None, of none that was offered: it is a new one then. Raises Gone, and Settled."""
        with self._db.transaction():
            row = self._row(number)
            if _whose(row) is not None:
                raise Settled
            if conta is None:
                self._db.run("UPDATE readings SET may_be = '[]', sure = 1 WHERE id = ?1", number)
                self._changed(number)
                return
            kept = Cartoes(self._store) if _is_fatura(row) else Contas(self._store)
            if conta not in (row["may_be"] or [one.id for one in kept.all()]):
                raise Settled
            self._is_of(row, conta)

    def _is_of(self, row: DbRow, conta: int) -> None:
        """So are the others that say the same number."""
        says, of = _number(row), row["proposed"]["of"]
        for one in [row, *(each for each in self._waiting(of) if says and _number(each) == says)]:
            if not self._there(one["id"]):
                continue
            self._db.run(
                f"UPDATE readings SET {of}_id = ?2, sure = 1 WHERE id = ?1 AND {of}_id IS NULL",
                one["id"],
                conta,
            )
            self._changed(one["id"])
            self._put_in(one["id"])

    def _waiting(self, of: str) -> list[DbRow]:
        """The ones of a conta, or of a cartão, that nobody knows yet."""
        rows = self._db.rows(
            "SELECT * FROM readings WHERE conta_id IS NULL AND cartao_id IS NULL ORDER BY id"
        )
        return [row for row in rows if row["proposed"]["of"] == of]

    def registered(self, conta: int, number: int | None = None) -> None:
        """A conta is new, or its number is. `number`: whose form it was confirmed with. The extratos that wait for this conta go on. It is part of the transaction that
        registers it. Raises Gone, and Settled when somebody else had said whose that extrato is."""
        one = Contas(self._store).one(conta)
        if number is not None:
            row = self._row(number)
            if _whose(row) is not None or _is_fatura(row):
                raise Settled
            self._is_of(row, conta)
        for row in self._waiting("conta"):
            says = Proposed(**row["proposed"])
            if not self._there(row["id"]) or not banks.same(says.bank or one.bank, one.bank):
                continue
            if says.number:
                if is_in(one.given.agency, one.given.number, says.agency, says.number):
                    self._is_of(row, conta)
            elif conta not in row["may_be"]:
                may_be = [*row["may_be"], conta]
                self._db.run("UPDATE readings SET may_be = ?2 WHERE id = ?1", row["id"], may_be)
                self._changed(row["id"])

    def card_registered(self, cartao: int, number: int | None = None) -> None:
        """A cartão is new, or its last digits are. As `registered`."""
        if number is not None:
            row = self._row(number)
            if _whose(row) is not None or not _is_fatura(row):
                raise Settled
            self._is_of(row, cartao)
        its = {each.digits for each in Cartoes(self._store).one(cartao).digits}
        for row in self._waiting("cartao"):
            if self._there(row["id"]) and row["proposed"]["digits"] in its:
                self._is_of(row, cartao)

    def proposed(self, number: int) -> Proposed:
        """What its file says of the conta or the cartão that it is of. Raises Gone, and Settled when that is known by now."""
        row = self._row(number)
        if _whose(row) is not None:
            raise Settled
        return Proposed(**row["proposed"])

    # --- reading --------------------------------------------------------------------------------------------------

    async def read(self, llm: LLM, asked: Asked) -> None:
        """All there is to read now. Raises what `asked` does: it goes on from there the next time."""
        while row := self._next():
            try:
                await self._read_some(row, llm, asked)
            except PerceptionError as exc:
                self._fail(row, str(exc))
            await asyncio.sleep(0)

    async def give_up(self) -> None:
        """The model could not be asked, time after time. What was not read by now is told."""
        row = self._next()
        if row is None:
            return
        with self._db.transaction():
            number = row["id"]
            if row["extrato"] is not None:
                self._left_out(number, None)
                return
            self._db.run(
                "UPDATE reading_lines SET outcome = 'lost' WHERE reading_id = ?1 AND outcome IS NULL",
                number,
            )
            if self._db.value("SELECT 1 FROM reading_lines WHERE reading_id = ?1", number):
                self._finish(self._row(number), last=True)
            else:
                self._fail(row, _nothing_read(row))

    def _next(self) -> DbRow | None:
        return self._db.row(
            "SELECT r.*, a.message_id, a.kind, a.format, a.file, a.sent_at FROM readings r"
            " JOIN attachments a ON a.id = r.attachment_id"
            " WHERE r.sure AND r.left_out IS NULL ORDER BY r.id LIMIT 1"
        )

    async def _read_some(self, row: DbRow, llm: LLM, asked: Asked) -> None:
        number = row["id"]
        if row["extrato"] is not None:
            extrato = Extrato.of_kept(row["extrato"])
            out = await asked(
                leaving.NAME,
                number,
                lambda spent: leaving.which(llm, extrato.movimentos, row["leave_out"], spent),
            )
            self._left_out(number, out)
            return
        lines = self._lines(number)
        if not lines:
            await self._open(row, llm)
            return
        open_ones = [line for line, outcome in lines if outcome is None]
        if not open_ones:
            self._finish(row)
            return
        rows = [line for line, _ in lines]
        said = [_said(one) for one in row["said"]]
        year, card = self._year(row, said), _is_fatura(row)
        for sheet, group in groupby(open_ones, key=lambda line: line.place.sheet):
            table = list(group)
            if table[0].cells is None or (sheet or "") in row["asked"]:
                continue
            table = [line for line in table if line.cells is not None]
            wrong = off_said(Extrato.of_kept(row["before"])) if row["before"] else ""
            read = await asked(
                columns.NAME,
                number,
                lambda spent, table=table, wrong=wrong: columns.read_table(  # type: ignore[misc]
                    llm, table, year, spent, off=wrong, hard=bool(wrong), card=card
                ),
            )
            self._keep(number, read or Read(), asked_about=sheet or "")
            return
        done = {line.number for line, outcome in lines if outcome is not None}
        nothing = {line.number for line, outcome in lines if outcome == "nothing"}
        part = next_part(rows, done, nothing, year)
        if part is None:
            return
        hard = row["time"] == 2 and sum(len(one.text) for one in rows) / 2500 <= HARD_PARTS
        read = await asked(
            "read_lines", number, lambda spent: read_part(llm, part, spent, hard=hard, card=card)
        )
        self._keep(number, read)

    async def _open(self, row: DbRow, llm: LLM) -> None:
        """Its lines, as they are in the file."""
        number = row["id"]
        attachment = Attachment(row["kind"], row["file"], format=row["format"])
        kept = row["attachment_id"]
        missed: list[dict[str, Any]] = []
        lines: list[tuple[Place, str]]
        cells: Sequence[tuple[int, Sequence[str]] | None] = ()
        if row["format"] is None:
            today = row["sent_at"].astimezone(self._store.tz).date()
            lines = [
                (Place(), _with_day(text, today))
                for text in await read_lines(llm, self._files, attachment)
            ]
        else:
            before = ReadBefore(
                await self._store.pages_read(kept),
                lambda *page: self._store.keep_page(kept, *page),
            )
            names = [user.name for user in await self._store.people()]
            found = (await perceive(llm, self._files, attachment, names, before)).document
            if found is None:
                raise PerceptionError(_nothing_read(row))
            lines, cells = found.lines, found.cells
            missed = not_read(found, FORMATS[row["format"]])
        if not lines:
            raise PerceptionError(_nothing_read(row))
        contas = Contas(self._store).all()
        apart: list[tuple[Place, str, tuple[int, Sequence[str]] | None]] = []
        for n, (place, text) in enumerate(lines):
            own = cells[n] if n < len(cells) else None
            texts = [text] if own else printed.side_by_side(text)
            apart += [(place, each, own) for each in texts]
        with self._db.transaction():
            if not self._there(number):
                return
            for n, (place, text, own) in enumerate(apart, 1):
                self._db.run(
                    "INSERT INTO reading_lines (reading_id, line, place, text, width, cells)"
                    " VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                    number,
                    n,
                    place.kept(),
                    hidden(text, contas),
                    (own[0] or None) if own else None,
                    hidden_in_cells(own[1], contas) if own else None,
                )
            self._db.run("UPDATE readings SET missed = ?2 WHERE id = ?1", number, missed)
            self._changed(number)

    def _keep(self, number: int, read: Read, *, asked_about: str | None = None) -> None:
        """What a part came to, all of it or none."""
        db = self._db
        with db.transaction():
            if not self._there(number):
                return
            for one in read.found:
                for line in one.lines:
                    db.run(
                        "UPDATE reading_lines SET outcome = 'movimento', of = ?3, occurred_on = ?4, cents = ?5,"
                        " called = ?6, bank_key = ?7 WHERE reading_id = ?1 AND line = ?2 AND outcome IS NULL",
                        *(number, line, one.lines[0], one.day, one.cents, one.text, one.key),
                    )
            for outcome, lines in (("nothing", read.nothing), ("lost", read.lost)):
                for line in lines:
                    db.run(
                        "UPDATE reading_lines SET outcome = ?3"
                        " WHERE reading_id = ?1 AND line = ?2 AND outcome IS NULL",
                        *(number, line, outcome),
                    )
            row = self._row(number)
            db.run(
                "UPDATE readings SET said = ?2, asked = ?3 WHERE id = ?1",
                number,
                [*row["said"], *(_kept(one) for one in read.said)],
                [*row["asked"], *([asked_about] if asked_about is not None else [])],
            )
            self._changed(number)

    # --- all its lines are read ------------------------------------------------------------------------------------

    def _finish(self, row: DbRow, *, last: bool = False) -> None:
        """`last`: it is not read again, whatever the sum is."""
        number = row["id"]
        with self._db.transaction():
            if not self._there(number):
                return
            there = self._db.rows(
                "SELECT * FROM reading_lines WHERE reading_id = ?1 ORDER BY line", number
            )
            lost = [
                (Place(**one["place"]), one["text"]) for one in there if one["outcome"] == "lost"
            ]
            extrato = self._extrato(row, there)
            before = Extrato.of_kept(row["before"]) if row["before"] else None
            best = extrato or before
            if best is None:
                empty = NOTHING_ON_IT if _is_fatura(row) else NOTHING_IN_IT
                self._fail(row, _nothing_read(row) if lost or row["missed"] else empty)
                return
            wrong = extrato is not None and self._off(extrato, _whose(row))
            if extrato is not None and wrong and row["time"] == 1 and not last:
                self._again(number, extrato, _named(lost))
                return
            missed = [*_named(lost), *row["missed"]]
            if before is not None:
                first = self._off(before, _whose(row))
                if extrato is None or wrong is None or (first and abs(first) <= abs(wrong or 0)):
                    best, missed = before, row["missed"]
                else:  # what the first reading had lost, this one read
                    missed = [
                        *_named(lost),
                        *(one for one in row["missed"] if not one.get("first")),
                    ]
            missed = [{"says": one["says"], "lines": one["lines"]} for one in missed]
            says = row["proposed"]
            if _is_fatura(row):  # what the form of a new cartão gets
                for name, day in (("closes", best.closes), ("due", best.due)):
                    says[name] = says[name] or (day and day.day)
            self._db.run(
                "UPDATE readings SET extrato = ?2, missed = ?3, proposed = ?4 WHERE id = ?1",
                number,
                best.kept(),
                missed,
                says,
            )
            if not row["leave_out"]:
                self._left_out(number, [])
            else:
                self._changed(number)

    def _again(self, number: int, extrato: Extrato, lost: list[dict[str, Any]]) -> None:
        row = self._row(number)
        self._db.run(
            "UPDATE readings SET time = 2, before = ?2, asked = '[]', said = '[]', missed = ?3"
            " WHERE id = ?1",
            number,
            extrato.kept(),
            [*(one | {"first": True} for one in lost), *row["missed"]],
        )
        self._db.run(
            "UPDATE reading_lines SET outcome = NULL, of = NULL, occurred_on = NULL, cents = NULL, called = NULL,"
            " bank_key = NULL WHERE reading_id = ?1",
            number,
        )
        self._changed(number)

    def _extrato(self, row: DbRow, there: Sequence[DbRow]) -> Extrato | None:
        movimentos: dict[int, Movimento] = {}
        for one in there:
            if one["outcome"] != "movimento":
                continue
            before = movimentos.get(one["of"])
            movimentos[one["of"]] = Movimento(
                one["occurred_on"],
                one["cents"],
                one["called"],
                (*(before.lines if before else ()), one["line"]),
                key=one["bank_key"],
            )
        if not movimentos:
            return None
        said = [_said(one) for one in row["said"]]
        every = tuple(movimentos.values())
        if _is_fatura(row):
            return self._fatura(row, there, said, every)
        days = [one.day for one in every]
        first = min([one.day for one in said if one.what == "first" and one.day] + days)
        last = max([one.day for one in said if one.what == "last" and one.day] + days)
        made = made_in([one["text"] for one in there])
        opening, closing = _balances(said, every, newest_first=days[0] > days[-1])
        # A period may end after the day the extrato was made.
        last = max(min(last, self._sent(row)), max(days))
        return Extrato(
            "conta", "", row["called"], first, last, every, opening=opening, closing=closing, made=made if made and made >= max(days) else None
        )  # fmt: skip

    def _fatura(
        self, row: DbRow, there: Sequence[DbRow], said: Sequence[Said], every: Sequence[Movimento]
    ) -> Extrato:
        lines = {one["line"]: one["text"] for one in there}
        days = {one.what: one.day for one in reversed(said) if one.day is not None}
        closes = days.get("closes")
        movimentos = cardfile.with_cards(
            every, lines, closes or (days["due"] - DUE_AFTER if "due" in days else None)
        )
        cents: dict[str, list[int]] = {"opening": [], "closing": []}
        for one in said:
            if one.cents is not None and one.cents not in cents[one.what]:
                cents[one.what].append(one.cents)
        opening, closing = cardfile.balances(cents["opening"], cents["closing"], movimentos)
        first, last = cardfile.period(movimentos)
        return Extrato(
            "cartao", "", row["called"], first, last, tuple(movimentos), opening=opening, closing=closing, closes=closes, due=days.get("due"),
            open=cardwords.says_open(list(lines.values())), made=made_in(list(lines.values())),
        )  # fmt: skip

    def _off(self, extrato: Extrato, conta: int | None) -> int | None:
        opening = extrato.opening if conta is None else self._kept.opening_of(extrato, conta)
        return off(opening, [one.cents for one in extrato.movimentos], extrato.closing)

    def _left_out(self, number: int, out: Sequence[int] | None) -> None:
        """Which movimentos are left out because a person said so. None: the model could not say."""
        with self._db.transaction():
            if not self._there(number):
                return
            row = self._row(number)
            missed = row["missed"]
            if out is None:
                says = "Não consegui separar o que vocês pediram para deixar de fora. Está tudo na lista."
                missed = [*missed, {"says": says, "lines": []}]
            self._db.run(
                "UPDATE readings SET left_out = ?2, missed = ?3 WHERE id = ?1",
                number,
                list(out or ()),
                missed,
            )
            self._changed(number)
            self._put_in(number)

    def _put_in(self, number: int) -> None:
        """Into the conferência, once it is read and its conta is known."""
        row = self._row(number)
        whose = _whose(row)
        if row["left_out"] is None or whose is None:
            return
        # Its conta may be registered only since the file was read.
        extrato = without_numbers(Extrato.of_kept(row["extrato"]), Contas(self._store).all())
        month = None
        if _is_fatura(row):
            extrato, month = self._of_month(row, extrato)
        attachment = row["attachment_id"]
        self._db.run("DELETE FROM readings WHERE id = ?1", number)  # and its lines
        self._kept.put_in(
            row["conferencia_id"],
            extrato,
            whose,
            attachment,
            month=month,
            missed=row["missed"],
            left_out=row["left_out"],
        )
        # What somebody who asks about the file later is told.
        there = self._db.value("SELECT count(*) FROM extratos WHERE attachment_id = ?1", attachment)
        self._db.run(
            "UPDATE attachments SET extracted = CASE WHEN ?3 > 1 THEN extracted || char(10, 10) ELSE '' END || ?2 WHERE id = ?1",
            attachment,
            extrato.in_words(),
            there,
        )
        if month is not None:  # nobody has to be asked for it any more
            self._store.items_changed(paying.waiting_for(self._store, row["cartao_id"]))

    def _of_month(self, row: DbRow, one: Extrato) -> tuple[Extrato, str]:
        """With what its cartão tells of it: which fatura it is, and whether it was still open."""
        cartao = Cartoes(self._store).ever(row["cartao_id"])
        name = self._db.value("SELECT name FROM attachments WHERE id = ?1", row["attachment_id"])
        if one.due is None and (due := faturas.day_in_name(cartao, name or "")) is not None:
            one = replace(one, due=due)
        month = faturas.month_of(cartao, one, name or "")
        closes = one.closes or cartao.in_month(month).closing(month)
        is_open = one.open or closes > min(self._sent(row), one.made or date.max)
        # The day it is due is its own from now on, whatever becomes of the ones of the cartão.
        due = one.due or cartao.in_month(month).due_day(month)
        return replace(one, open=is_open, due=due), month

    def _fail(self, row: DbRow, says: str) -> None:
        with self._db.transaction():
            if self._there(row["id"]):
                self._kept.leave_reading(row["id"], says, told=True)

    # --- what there is --------------------------------------------------------------------------------------------

    def _there(self, number: int) -> bool:
        """Its message may have been deleted, or the conferência discarded, while the model thought."""
        return bool(self._db.value("SELECT 1 FROM readings WHERE id = ?1", number))

    def _row(self, number: int) -> DbRow:
        row = self._db.row(
            "SELECT r.*, a.sent_at FROM readings r JOIN attachments a ON a.id = r.attachment_id"
            " WHERE r.id = ?1",
            number,
        )
        if row is None:
            raise Gone
        return row

    def _lines(self, number: int) -> list[tuple[Row, str | None]]:
        return [
            (
                Row(
                    one["line"],
                    Place(**one["place"]),
                    one["text"],
                    None if one["cells"] is None else tuple(one["cells"]),
                    one["width"],
                ),
                one["outcome"],
            )
            for one in self._db.rows(
                "SELECT * FROM reading_lines WHERE reading_id = ?1 ORDER BY line", number
            )
        ]

    def _sent(self, row: DbRow) -> date:
        return row["sent_at"].astimezone(self._store.tz).date()

    def _year(self, row: DbRow, said: Iterable[Said]) -> Year:
        days = {one.what: one.day for one in said}
        last = days.get("last") or days.get("closes") or days.get("due")
        return Year(days.get("first"), last, self._sent(row))

    def _changed(self, number: int) -> None:
        self._store.items_changed(
            [
                self._db.value(
                    "SELECT f.message_id FROM readings r JOIN conferencias f ON f.id = r.conferencia_id"
                    " WHERE r.id = ?1",
                    number,
                )
            ]
        )


def _is_fatura(row: DbRow) -> bool:
    return row["proposed"]["of"] == "cartao"


def _whose(row: DbRow) -> int | None:
    """Its conta, or its cartão, below zero, as everywhere in conferencias.py."""
    return -row["cartao_id"] if row["cartao_id"] is not None else row["conta_id"]


def _nothing_read(row: DbRow) -> str:
    return NO_FATURA_READ if _is_fatura(row) else NOTHING_READ


def _number(row: DbRow) -> tuple[str, str, str] | None:
    """Of the conta or the cartão, as the file says it. None: it does not."""
    says = Proposed(**row["proposed"])
    if says.of == "cartao":
        return (says.bank, "", says.digits) if says.digits else None
    return (says.bank, says.agency, says.number) if says.number else None


def off_said(extrato: Extrato) -> str:
    wrong = off(extrato.opening, [one.cents for one in extrato.movimentos], extrato.closing)
    return fmt_cents(wrong) if wrong else ""


def _balances(
    said: Sequence[Said], movimentos: Sequence[Movimento], *, newest_first: bool
) -> tuple[int | None, int | None]:
    """A file may say each of them several times, and not always the same: of all that are there, the two that make the sum right. If none do,
    the ones that stand where they should."""
    ordered = sorted(said, key=lambda one: one.line, reverse=newest_first)
    opening = [one.cents for one in ordered if one.what == "opening" and one.cents is not None]
    closing = [one.cents for one in ordered if one.what == "closing" and one.cents is not None]
    total = [one.cents for one in movimentos]
    for before, after in product(opening, reversed(closing)):
        if off(before, total, after) == 0:
            return before, after
    return next(iter(opening), None), next(reversed(closing), None)


def _kept(one: Said) -> dict[str, Any]:
    return asdict(one) | {"day": one.day.isoformat() if one.day else None}


def _said(kept: Mapping[str, Any]) -> Said:
    day = kept["day"] and date.fromisoformat(kept["day"])
    return replace(Said(kept["what"], kept["line"], kept["cents"]), day=day)


def _with_day(text: str, today: date) -> str:
    """A bank's app writes "Hoje" and "Ontem" over the movimentos of these days."""
    found = re.match(r"\W*(hoje|ontem)\b", text, re.IGNORECASE)
    if found is None or printed.days(text):
        return text
    day = date.fromordinal(today.toordinal() - (found[1].casefold() == "ontem"))
    return f"{day:%d/%m/%Y} {text}"


# --- what was not read ----------------------------------------------------------------------------------------------


def _named(lost: Sequence[tuple[Place, str]]) -> list[dict[str, Any]]:
    if not lost:
        return []
    one = len(lost) == 1
    says = f"Não consegui entender {places.count(len(lost), 'linha', 'linhas')} do arquivo. Se {'for' if one else 'forem'} de alguma movimentação, ela está faltando aqui."
    return [
        {
            "says": says,
            "lines": [f"{place}: {text}" if str(place) else text for place, text in lost[:QUOTED]]
            + ([f"E mais {len(lost) - QUOTED}."] if len(lost) > QUOTED else []),
        }
    ]


def not_read(content: Content, words: Format) -> list[dict[str, Any]]:
    says = []
    if content.beyond:
        says.append(
            f"Não li {places.pages(content.beyond)} {words.of}: {LIMITS}. Peça ao banco um período menor."
        )
    if content.stopped:
        says.append(
            f"Não li {words.the} {content.stopped.onward}: {LIMITS}. Peça ao banco um período menor."
        )
    if content.skipped:
        says.append(
            f"Não li {places.pages(content.skipped)} {words.of}, porque só leio até {MAX_SCANNED} páginas "
            "escaneadas por arquivo."
        )
    if content.unread:
        says.append(f"Não consegui ler {places.pages(content.unread)} {words.of}.")
    if content.unsolved:
        says.append(
            f"Não li algumas fórmulas {words.of}, porque ela foi salva sem o resultado delas: "
            f"{places.by_sheet(content.unsolved)}."
        )
    if content.hidden:
        one = len(content.hidden) == 1
        says.append(
            f"Não li {'a aba oculta' if one else 'as abas ocultas'} {words.of}: {', '.join(content.hidden[:20])}."
        )
    if content.pictures:
        one = content.pictures == 1
        says.append(
            f"Não li {'a imagem que está' if one else f'as {content.pictures} imagens que estão'} dentro {words.of}."
        )
    return [{"says": one, "lines": []} for one in says]


__all__ = ["Asked", "Found", "NoAnswer", "Readings", "Settled"]
