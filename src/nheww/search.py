"""Finding things in the conversa by their words.

What can be found is what the conversa shows (web/conversa._visible): what people and nheww wrote,
the lançamentos and the pending entries, and what was read from files. Two things only are left
out: the names of people, which are not what somebody said, and a file whose message was deleted.

**Nothing is stored.** The words are kept in memory in the form they are compared in, and are read
again from the database when nheww starts. So there is no second copy in the file, or in its
backups, of something that is to be erased, and nothing to bring up to date there. What keeps this
in step is what keeps the devices in step: every item that is not as it was takes the next number
of the conversa's sequence, and each search first reads the items above the last number it knows.
What was read from a file changes nothing that people see, so for that there is
`Database.files_read`.

**One result for one thing.** A lançamento is one, as is what was put into a meta, however many items show it, and so are it, the
message it came from and its receipt. A file is one, whichever of its lines match.
"""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from typing import Any, Literal, NamedTuple

from . import metas, previstos
from .store import Store
from .text import amount_shown, fmt_cents, in_one_line, parcelas_shown

ROUND = 30  # results at a time
AT_ONCE = 200  # items read without letting anything else run
AROUND = 160  # characters shown of a long text, and how many of them before the first match
BEFORE = 40


# --- words ----------------------------------------------------------------------------------------


class _Folds(dict[int, str]):
    """Each character as it is compared: small, without its accent. One can become none (an
    accent by itself) or several ("ﬁ")."""

    def __missing__(self, code: int) -> str:
        plain = unicodedata.normalize("NFKD", chr(code)).lower()
        plain = "".join(
            c for c in unicodedata.normalize("NFKD", plain) if not unicodedata.combining(c)
        )
        self[code] = plain
        return plain


_FOLDS = _Folds({0: ""})  # no text has the mark below


def fold(text: str) -> str:
    return text.translate(_FOLDS)


# Where a word begins: after anything but a letter or a digit. The cents of an amount and its last
# thousands are no beginning.
_BEGINNING = re.compile(r"(?<![^\W_])(?=[^\W_])(?!(?<=\d[.,])\d)")


def _marked(folded: str) -> str:
    """With a mark before every word, so that looking for the beginning of one is only looking for
    a piece of text: 15,000 of them take a millisecond or two that way, and thirty with a pattern."""
    return _BEGINNING.sub("\0", folded)


class Word:
    """One word that is looked for. The beginning of a word is enough, and an amount is found with
    and without the points of its thousands, and with a point for its comma."""

    def __init__(self, text: str) -> None:
        self.ways = _ways(text)
        self.marked = [_marked(way) for way in self.ways]
        # What does not begin with a letter or a digit is a sign, and is found anywhere.
        start = r"(?<![^\W_])" if re.match(r"[^\W_]", text) else ""
        if text[0].isdecimal():
            start += r"(?<!\d[.,])"
        elif re.match(r"[.,]\d", text):
            self.marked.append(text)  # ",90" is also the end of an amount
        self.pattern = re.compile(start + f"(?:{'|'.join(map(re.escape, self.ways))})")

    def in_(self, folded: str) -> bool:
        return self.pattern.search(folded) is not None

    def among[K](self, texts: dict[K, str]) -> set[K]:
        """The ones that have it, of texts that are `_marked`."""
        return {key for way in self.marked for key, text in texts.items() if way in text}


def _ways(word: str) -> list[str]:
    ways = [word]
    if re.fullmatch(r"\d+\.\d\d", word):  # "45.90"
        word = word.replace(".", ",")
        ways.append(word)
    number = re.fullmatch(r"(\d{1,3}(?:\.\d{3})+|\d+)(,\d{0,2})?", word)
    if number:
        whole, cents = number[1].replace(".", ""), number[2] or ""
        ways.append(whole + cents)
        if len(whole) > 3 and whole[0] != "0":
            ways.append(f"{int(whole):,}".replace(",", ".") + cents)
    return sorted(set(ways), key=len, reverse=True)


def words_of(typed: str) -> list[Word]:
    apart = re.sub(r"r\$(?=\d)", "r$ ", fold(typed)).split()
    texts = list(dict.fromkeys(apart))
    # "pa padaria": the longer one says it all.
    return [
        Word(text)
        for text in texts
        if text[0].isdecimal()
        or not any(other != text and other.startswith(text) for other in texts)
    ]


class Span(NamedTuple):
    text: str
    match: bool


def spans(text: str, words: Sequence[Word], around: int | None = None) -> list[Span]:
    """A text with its matches apart; with `around`, only so much of it, where most of the words are."""
    places: list[int] = []  # of each character of the folded text, in the text
    folded = ""
    for at, char in enumerate(text):
        plain = _FOLDS[ord(char)]
        folded += plain
        places += [at] * len(plain)
    places.append(len(text))
    found = sorted(
        (places[hit.start()], places[hit.end() - 1] + 1, number)
        for number, word in enumerate(words)
        for hit in word.pattern.finditer(folded)
    )
    first, last = 0, len(text)
    if around is not None and len(text) > around:
        first, last = _window(text, found, around)
    said: list[Span] = []

    def add(piece: str, match: bool) -> None:
        if piece:
            said.append(Span(piece, match))

    at = first
    for start, end, _ in found:
        while end < len(text) and not _FOLDS[ord(text[end])]:
            end += 1  # the accent that is a character of its own
        start, end = max(start, at), min(end, last)
        if start < end:
            add(text[at:start], False)
            add(text[start:end], True)
            at = end
    add(text[at:last], False)
    if first > 0:
        said.insert(0, Span("…", False))
    if last < len(text):
        said.append(Span("…", False))
    return said


def _window(text: str, found: list[tuple[int, int, int]], around: int) -> tuple[int, int]:
    def begins(start: int) -> int:
        return max(0, start - BEFORE)

    def of(start: int) -> int:
        end = begins(start) + around
        return len({number for from_, to, number in found if from_ >= start and to <= end})

    start = max((one[0] for one in found), key=of, default=0)  # the first of the best
    first = begins(start)
    last = min(len(text), first + around)
    if first > 0:  # not in the middle of a word, unless it never ends
        space = text.find(" ", first, start)
        first = space + 1 if space >= 0 else first
    if last < len(text):
        space = text.rfind(" ", start + around // 2, last + 1)
        last = space if space >= 0 else last
    return first, last


# --- what there is ----------------------------------------------------------------------------------

# The names nheww's own reading of a picture gives to its lines (prompts.VISION_INSTRUCTIONS): not on
# the receipt. The ones in _ABOUT say something of the reading, and not what is written there.
_ABOUT = re.compile(r"(?:TYPE|TIME ZONE|LEGIBILITY):")
_NAMED = re.compile(
    r"(?:TOTAL AMOUNT|DATE AND TIME|PAYMENT METHOD|PAID BY|PAID TO|MERCHANT|INSTALLMENTS|ITEMS|OTHER DETAILS):\s*"
)


def _written(reading: str) -> str:
    lines = [
        _NAMED.sub("", line, count=1) for line in reading.split("\n") if not _ABOUT.match(line)
    ]
    return "\n".join(line for line in lines if line.strip().lower() not in ("", "not shown"))


Key = tuple[str, int]
Gone = Literal["expired", "lost"] | None  # why a file cannot be opened any more (Store._files)


@dataclass(slots=True)
class _File:
    id: int
    kind: Literal["image", "document"]
    name: str
    text: str  # what was read from it, by lines
    gone: Gone


@dataclass(slots=True)
class _Shown:
    """A lançamento, a pending entry or what was put into a meta, as an item shows it."""

    key: Key  # the same for every item that shows the same one
    title: str
    amount: str
    said: list[str]  # the rest of what can be found, the most telling first
    state: Literal["excluded", "pending", "discarded"] | None
    source: int | None  # the message it came from
    receipt: int | None
    recorded: bool  # the item is the line it was recorded with, or waits on


@dataclass(slots=True)
class _Item:
    place: int
    author: tuple[int, str] | None  # None: nheww. Of a lançamento: who told it
    at: datetime
    text: str
    entry: _Shown | None
    files: list[_File]


class _Hit(NamedTuple):
    place: int
    file: int | None = None
    entry: bool = False


@dataclass(frozen=True)
class Result:
    place: int
    file: int | None  # its number: with the place, what tells a result from the others
    kind: Literal["message", "entry", "file"]
    file_kind: Literal["image", "document"] | None
    author: tuple[int, str] | None
    at: datetime
    title: list[Span]
    amount: list[Span]
    text: list[Span]
    state: Literal["excluded", "pending", "discarded"] | None
    gone: Gone  # of the file, or of the one that `text` was read from


@dataclass(frozen=True)
class Found:
    results: list[Result]
    count: int  # of all there are
    before: int | None  # what to ask for to get the next ones; None: there are none
    words: list[str]  # every way of writing them that was looked for


class Search:
    def __init__(self, store: Store) -> None:
        self._store, self._db = store, store.db
        self._known = 0  # the number of the latest change that was read
        self._reading = asyncio.Lock()
        # What is compared, folded and marked: the words of the items that are no lançamento, by place,
        # of files by their number, and of each lançamento as one of its items shows it.
        self._texts: dict[int, str] = {}
        self._files: dict[int, str] = {}
        self._entries: dict[Key, str] = {}
        self._lines: dict[Key, dict[int, _Shown]] = {}  # the items that show each one, by place
        self._key: dict[int, Key] = {}  # of the items that show one
        self._sent: dict[int, list[int]] = {}  # the files of each message
        self._sent_with: dict[int, int] = {}  # the message of each file
        # Of each lançamento, its line and what it came from: worked out once, and again after a change.
        # One letter alone finds tens of thousands of them.
        self._traced: dict[Key, tuple[int, set[int], set[int]]] = {}

    async def refresh(self) -> None:
        """Read what is new. The first time that is everything, so nheww does it as it starts."""
        async with self._reading:
            while True:
                items = await self._items(
                    f"m.changed > ?1 ORDER BY m.changed LIMIT {AT_ONCE}", self._known
                )
                for changed, place, item in items:
                    self._keep(place, item)
                    self._known = changed
                if len(items) < AT_ONCE:
                    break
                await asyncio.sleep(0)
            read, self._db.files_read = self._db.files_read, set()
            for _, place, item in await self._at(read):
                self._keep(place, item)

    async def find(self, typed: str, before: int | None = None) -> Found:
        """What has all of these words, the newest first: a round of it, of what is `before` a place."""
        words = words_of(typed)
        ways = list(dict.fromkeys(way for word in words for way in word.ways))
        if not words:
            return Found([], 0, None, ways)
        await self.refresh()
        hits = sorted(self._hits(words), key=lambda hit: hit.file or 0)
        hits.sort(key=itemgetter(0), reverse=True)  # by place, and the files of one stay in order
        left = [hit for hit in hits if before is None or hit.place < before]
        # The files of one message are never in two rounds.
        end = min(ROUND, len(left))
        while 0 < end < len(left) and left[end].place == left[end - 1].place:
            end += 1
        results = await self._results(left[:end], words)
        return Found(results, len(hits), left[end - 1].place if end < len(left) else None, ways)

    # --- what matches -----------------------------------------------------------------------------

    def _hits(self, words: Sequence[Word]) -> list[_Hit]:
        texts = [word.among(self._texts) for word in words]
        files = [word.among(self._files) for word in words]
        entries = [word.among(self._entries) for word in words]
        if not all(map(any, zip(texts, files, entries, strict=True))):
            return []  # nothing at all has one of them
        hits: list[_Hit] = []
        # What is already in a result: messages by their place, files by their number.
        messages_told, files_told = set[int](), set[int]()
        whole = set.intersection(*entries)
        for key in whole:
            line, sources, receipts = self._trace(key)
            hits.append(_Hit(line, entry=True))
            messages_told |= sources
            files_told |= receipts
        with_files = set[int]()
        # A file has at least one of the words, and what was written with it may have the others.
        for number in set.union(*files) - files_told:
            place = self._sent_with[number]
            if all(number in f or place in t for f, t in zip(files, texts, strict=True)):
                hits.append(_Hit(place, number))
                files_told.add(number)
                with_files.add(place)
        for place in set.intersection(*texts) - with_files - messages_told:
            hits.append(_Hit(place))
            messages_told.add(place)
        messages_told |= with_files
        # Some of the words in the lançamento, and the others in what it came from.
        for key in set.union(*entries) - whole:
            line, sources, receipts = self._trace(key)
            if sources & messages_told or receipts & files_told:
                continue
            if all(
                key in e or sources & t or receipts & f
                for e, t, f in zip(entries, texts, files, strict=True)
            ):
                hits.append(_Hit(line, entry=True))
        return hits

    def _trace(self, key: Key) -> tuple[int, set[int], set[int]]:
        found = self._traced.get(key)
        if found is None:
            found = self._traced[key] = (self._line(key), *self._came_from(key))
        return found

    def _line(self, key: Key) -> int:
        """The item that stands for a lançamento: where it was recorded."""
        lines = self._lines[key]
        return min(lines, key=lambda place: (not lines[place].recorded, place))

    def _came_from(self, key: Key) -> tuple[set[int], set[int]]:
        """The messages a lançamento came from, and the files. A file that came alone was read for
        it, also when nobody said that it is the receipt."""
        lines = self._lines[key].values()
        sources = {one.source for one in lines if one.source is not None}
        receipts = {one.receipt for one in lines if one.receipt is not None}
        for source in sources:
            if len(files := self._sent.get(source, ())) == 1:
                receipts.update(files)
        return sources, receipts

    def _holding(self, sources: set[int], receipts: set[int]) -> set[int]:
        """The messages that have these files."""
        return sources | {self._sent_with[one] for one in receipts if one in self._sent_with}

    # --- what is shown of it -------------------------------------------------------------------------

    async def _results(self, hits: Sequence[_Hit], words: Sequence[Word]) -> list[Result]:
        wanted = {hit.place for hit in hits}
        for hit in hits:
            if hit.entry:
                wanted |= self._holding(*self._came_from(self._key[hit.place]))
        items = {place: item for _, place, item in await self._at(wanted) if item is not None}
        return [self._result(hit, items, words) for hit in hits if hit.place in items]

    def _result(self, hit: _Hit, items: dict[int, _Item], words: Sequence[Word]) -> Result:
        item = items[hit.place]
        of = {
            "place": hit.place, "file": hit.file, "author": item.author, "at": item.at,
            "file_kind": None, "title": [], "amount": [], "state": None, "gone": None,
        }  # fmt: skip
        if hit.entry and item.entry is not None:
            entry = item.entry
            text = _best(entry.said, words)
            shown = [fold(one) for one in (entry.title, entry.amount, *entry.said)]
            if not all(any(word.in_(one) for one in shown) for word in words):
                sources, receipts = self._came_from(entry.key)
                there = [items[one] for one in self._holding(sources, receipts) if one in items]
                texts = [one.text for one in there if one.place in sources]
                read = [file for one in there for file in one.files if file.id in receipts]
                lines = [_line(file, words) for file in read]
                missing = [w for w in words if not any(w.in_(one) for one in shown)]
                text = _best([*texts, *lines], missing)
                if text and text not in texts and text in lines:
                    of["gone"] = read[lines.index(text)].gone
            of |= {
                "kind": "entry",
                "title": spans(entry.title, words),
                "amount": spans(entry.amount, words),
                "state": entry.state,
            }
            return Result(**of, text=spans(text, words, AROUND))
        if hit.file is not None:
            [file] = [one for one in item.files if one.id == hit.file]
            of |= {"kind": "file", "file_kind": file.kind, "title": spans(file.name, words)}
            of["gone"] = file.gone
            return Result(**of, text=spans(_line(file, words), words, AROUND))
        return Result(**of | {"kind": "message"}, text=spans(item.text, words, AROUND))

    # --- reading the conversa ------------------------------------------------------------------------

    def _keep(self, place: int, item: _Item | None) -> None:
        self._texts.pop(place, None)
        if place in self._sent or (item is not None and item.files):
            self._traced.clear()  # a file of a message is the receipt of what came from it
        for number in self._sent.pop(place, ()):
            del self._files[number], self._sent_with[number]
        before = self._key.pop(place, None)
        if before is not None:
            del self._lines[before][place]
            self._keep_entry(before)
        if item is None:
            return
        if item.text:
            self._texts[place] = _marked(fold(item.text))
        for file in item.files:
            self._files[file.id] = _marked(fold(f"{file.name}\n{file.text}"))
            self._sent_with[file.id] = place
            self._sent.setdefault(place, []).append(file.id)
        if item.entry is not None:
            self._key[place] = item.entry.key
            self._lines.setdefault(item.entry.key, {})[place] = item.entry
            self._keep_entry(item.entry.key)

    def _keep_entry(self, key: Key) -> None:
        self._traced.pop(key, None)
        if not self._lines[key]:
            del self._lines[key], self._entries[key]
            return
        entry = self._lines[key][self._line(key)]
        self._entries[key] = _marked(fold("\n".join([entry.title, entry.amount, *entry.said])))

    async def _at(self, places: Collection[int]) -> list[tuple[int, int, _Item | None]]:
        if not places:
            return []
        return await self._items(
            "m.id IN (SELECT value FROM json_each(?1))", json.dumps(sorted(places))
        )

    async def _items(self, which: str, *args: Any) -> list[tuple[int, int, _Item | None]]:
        """Items of the conversa: the number of their latest change, their place, and what can be
        found of them; None when they show nothing. Lighter than Store.conversa, which has all that
        a device shows of an item."""
        rows = self._db.rows(
            f"""
            SELECT m.id, m.changed, m.kind, m.direction, m.text, m.reply_to, m.done, m.whole,
                   m.created_at, m.user_id, u.name AS person, m.transaction_id,
                   m.deleted_at IS NOT NULL AS deleted,
                   p.id AS pending_id, p.draft, p.status AS pending_status,
                   q.text AS question, q.options, q.status, q.answer, q.pending_id AS asked_about,
                   t.kind AS entry_kind, t.amount_cents, t.currency, t.description,
                   t.purchase_id, t.attachment_id, t.status AS entry_status,
                   k.name AS counterparty, c.name AS category, a.name AS conta, b.name AS to_conta, v.fixo_id, v.month,
                   s.id AS saving_id, s.told_in,
                   CASE WHEN m.done = 'registrado' OR p.id IS NOT NULL THEN (
                       SELECT id FROM messages WHERE thread_id = m.thread_id
                       AND (turn, id) < (m.turn, m.id) AND direction = 'in' AND kind <> 'button'
                       ORDER BY turn DESC, id DESC LIMIT 1) END AS source
            FROM messages m
            LEFT JOIN users u ON u.id = m.user_id
            LEFT JOIN pending_entries p ON p.message_id = m.id
            LEFT JOIN questions q ON q.id = CASE WHEN p.id IS NULL
                THEN (SELECT id FROM questions WHERE message_id = m.id)
                ELSE (SELECT max(id) FROM questions WHERE pending_id = p.id) END
            LEFT JOIN transactions t ON t.id = m.transaction_id
            LEFT JOIN counterparties k ON k.id = t.counterparty_id
            LEFT JOIN categories c ON c.id = t.category_id
            LEFT JOIN contas a ON a.id = t.conta_id
            LEFT JOIN contas b ON b.id = t.to_conta_id
            LEFT JOIN previstos v ON v.message_id = m.id
            LEFT JOIN savings s ON s.message_id = m.id
            WHERE {which}
            """,
            *args,
        )
        files = self._read_files([row["id"] for row in rows if row["direction"] == "in"])
        return [
            (row["changed"], row["id"], await self._item(row, files.get(row["id"], [])))
            for row in rows
        ]

    async def _item(self, row: Any, files: list[_File]) -> _Item | None:
        again = row["asked_about"] is not None and row["pending_id"] is None
        if row["deleted"] or row["kind"] == "button" or (again and row["reply_to"] is None):
            return None
        entry, texts = await self._entry(row), []
        if row["direction"] == "in":
            texts.append(" ".join((row["text"] or "").split()))
        elif entry is None:
            texts.append(in_one_line(row["text"] or ""))
            texts += _answers(row)
        if row["fixo_id"] is not None and entry is None:
            one = previstos.one(self._db, row["fixo_id"], row["month"])
            texts += [one.counterparty, one.category or ""]
        text = " · ".join(filter(None, texts))
        if not (text or files or entry):
            return None
        author = (row["user_id"], row["person"]) if row["user_id"] is not None else None
        mine = row["direction"] == "in" or entry is not None
        return _Item(row["id"], author if mine else None, row["created_at"], text, entry, files)

    async def _entry(self, row: Any) -> _Shown | None:
        if row["saving_id"] is not None:
            saving = metas.saving(self._db, row["saving_id"])
            return _Shown(
                key=("saving", saving.id),
                title=saving.name,
                amount=f"R$ {fmt_cents(saving.cents)}",
                said=[metas.moved_said(saving)],
                state="excluded" if saving.excluded_at else None,
                source=row["told_in"],
                receipt=None,
                recorded=True,
            )
        if row["pending_id"] is not None and row["pending_status"] != "recorded":
            draft, waits = row["draft"], row["pending_status"] == "open"
            title = draft.get("counterparty") or draft.get("description") or draft.get("category")
            return _Shown(
                key=("pending", row["pending_id"]),
                title=title or "Lançamento",
                amount=amount_shown(draft) if draft.get("amount") is not None else "",
                said=[
                    _together(draft.get("description"), draft.get("category")),
                    _between(draft.get("kind"), draft.get("account"), draft.get("to_account")),
                    *([in_one_line(row["question"] or ""), *_answers(row)] if waits else []),
                ],
                state="pending" if waits else "discarded",
                source=row["source"],
                receipt=None,
                recorded=True,
            )
        if row["transaction_id"] is None or not (row["done"] or row["pending_id"]):
            return None
        amount = {
            "kind": row["entry_kind"],
            "amount": f"{row['amount_cents'] // 100}.{row['amount_cents'] % 100:02d}",
            "currency": row["currency"],
        }
        key, parcelas, status = ("entry", row["transaction_id"]), None, row["entry_status"]
        if row["purchase_id"] is not None:
            whole = await self._store.get_transaction(
                row["transaction_id"], whole=bool(row["whole"])
            )
            assert whole is not None  # noqa: S101 - the row above has it
            amount, parcelas, status = whole, parcelas_shown(whole), whole["status"]
            if row["whole"]:
                key = ("purchase", row["purchase_id"])
        return _Shown(
            key=key,
            title=row["counterparty"],
            amount=amount_shown(amount),
            said=[
                _together(row["description"], row["category"]),
                parcelas or "",
                _between(row["entry_kind"], row["conta"], row["to_conta"]),
            ],
            state="excluded" if status == "void" else None,
            source=row["source"],
            receipt=row["attachment_id"],
            recorded=row["done"] == "registrado" or row["pending_id"] is not None,
        )

    def _read_files(self, places: Collection[int]) -> dict[int, list[_File]]:
        """The files of messages. Of a long document its lines are taken, because the ones of a lançamento
        that was erased have no text any more. What is said in an audio is the text of its message."""
        found: dict[int, list[_File]] = {}
        for row in self._db.rows(
            "SELECT a.id, a.message_id, a.kind, a.name, a.extracted,"
            " CASE WHEN a.expired_at IS NOT NULL THEN 'expired' WHEN f.file IS NULL THEN 'lost' END AS gone,"
            " (SELECT group_concat(text, char(10)) FROM"
            "  (SELECT text FROM document_lines WHERE attachment_id = a.id ORDER BY line)) AS lines"
            " FROM attachments a LEFT JOIN files f ON f.file = a.file"
            " WHERE a.message_id IN (SELECT value FROM json_each(?1))"
            " AND a.kind <> 'voice' AND a.erased_at IS NULL ORDER BY a.id",
            json.dumps(list(places)),
        ):
            read = row["extracted"] or ""
            text = _written(read) if row["kind"] == "image" else row["lines"] or read
            file = _File(row["id"], row["kind"], row["name"] or "", text, row["gone"])
            found.setdefault(row["message_id"], []).append(file)
        return found


def _together(description: str | None, category: str | None) -> str:
    return ", ".join(filter(None, (description, category)))


def _between(kind: str | None, conta: str | None, to: str | None) -> str:
    """The contas of a lançamento, as a result of the search tells them."""
    if kind != "transfer":
        return conta or ""
    return ", ".join(f"{word} {one}" for word, one in (("de", conta), ("para", to)) if one)


def _answers(row: Any) -> list[str]:
    """What a question can be answered with, or the option that was chosen. An answer in somebody's
    own words is a message."""
    options = row["options"] or []
    if row["status"] == "open":
        return options
    return [row["answer"]] if row["answer"] in options else []


def _best(texts: Iterable[str], words: Sequence[Word]) -> str:
    """The first of the ones with the most words."""
    return max(texts, key=lambda text: _count(fold(text), words), default="")


def _count(folded: str, words: Sequence[Word]) -> int:
    return sum(word.in_(folded) for word in words)


def _line(file: _File, words: Sequence[Word]) -> str:
    """The line of a file that matched; "" when only its name did."""
    lines = file.text.split("\n")
    counts = [_count(line, words) for line in fold(file.text).split("\n")]
    best = max(range(len(lines)), key=counts.__getitem__)
    return " ".join(lines[best].split()) if counts[best] else ""
