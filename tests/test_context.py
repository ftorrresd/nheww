"""What the model reads: text from outside cannot pass for what the program writes.

Not a list of tricks. Whatever a text holds, what the program itself wrote (headings, speakers,
marks, separators) has to be the same as with a harmless one, and the text has to be there whole.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import re

import pytest

from nheww.cartoes import Cartao, Digits
from nheww.cartoes import Terms as CardTerms
from nheww.columns import read_table
from nheww.comparing import Entered
from nheww.comparing import Told as ToldOne
from nheww.contas import Conta, Given
from nheww.documents import Document, Line, part_context
from nheww.extrato import Movimento
from nheww.leaving import which
from nheww.linereading import Row, next_part, read_part
from nheww.metas import Meta, Saving
from nheww.models import Inbound, User
from nheww.one_call import Spent
from nheww.places import Place
from nheww.previstos import Fixo, Previsto, Terms, Told
from nheww.printed import Year
from nheww.prompts import build_context
from nheww.recognising import recognise
from nheww.router import Router
from nheww.settling import Candidate, Item, Known, Part
from nheww.settling import context as part_of_extrato
from tests.helpers import say

NOW = dt.datetime(2026, 12, 2, 15, 30)
STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
OUTSIDE = re.compile(r"^( *\||\d+\|)(?: (.*))?$")


def context(text: str) -> str:
    """One with everything a context can have, and `text` wherever text comes from outside."""
    entry = {
        "id": 7, "kind": "expense", "amount": "45.00", "currency": "BRL", "date": "2026-12-01", "time": "12:30",
        "description": text, "method": "pix", "categories": [text], "person": "Ana", "counterparty": text,
        "card": text, "installments": 2, "notes": text, "receipt": 3, "status": "confirmed",
    }
    lines = [
        Line(1, Place(page=1), text, "nothing"), Line(2, Place(page=1), text, "pending", note=text), Line(3, Place(page=2), text), Line(4, Place(row=2, sheet=text), text),
    ]
    long = Document(5, 2, "pdf", lines=lines)
    files = [
        {"id": 1, "kind": "image", "extracted": text},
        {"id": 3, "kind": "document", "format": "pdf", "extracted": text, "document": Document(3, 2, "pdf", blank=[2])},
        {"id": 4, "kind": "document", "format": "text", "extracted": text, "document": Document(4, None, "text", stopped=Place(row=9))},
        {"id": 5, "kind": "document", "format": "pdf", "extracted": text, "document": long},
        {"id": 7, "kind": "document", "format": "csv", "extracted": text, "document": Document(7, None, "csv", lines=[Line(1, Place(row=1), text, "nothing")])},
        {"id": 8, "kind": "document", "format": "xlsx", "extracted": text, "document": Document(8, None, "xlsx", lines=[Line(1, Place(row=1, sheet=text), text, "pending", note=text)], stopped=Place(row=9, sheet=text), hidden=[text], unsolved=[Place(row=1, sheet=text)])},
        {"id": 6, "kind": "image", "extracted": None},
    ]
    transcript = [
        {"direction": "in", "kind": "file", "person": "Ana", "text": text, "quoted": text, "attachments": files},
        {"direction": "out", "kind": "question", "person": "Ana", "text": text, "attachments": [], "about": 7, "options": [text, text], "question_status": "open"},
        {"direction": "out", "kind": "question", "person": "Ana", "text": text, "attachments": [], "pending": 4, "pending_status": "recorded", "recorded": 7, "options": [text]},
        {"direction": "in", "kind": "button", "person": "Ana", "text": text, "attachments": [], "answers": 4},
        {"direction": "out", "kind": "text", "person": "Ana", "text": text, "attachments": []},
        {"direction": "in", "kind": "text", "person": "Ana", "text": text, "attachments": []},
        {"direction": "in", "kind": "media", "person": "Ana", "text": text, "attachments": [], "spoken": True},
    ]
    draft = {"kind": "expense", "amount": "45.00", "counterparty": text, "categories": [text], "description": text, "method": "pix", "card": text, "date": "2026-12-01", "notes": text}
    pending = {
        "id": 5, "thread_id": 1, "draft": draft, "person": "Ana", "told_at": NOW.astimezone(), "subject": text, "question": text, "options": [text, text],
    }
    terms = Terms("2026-11", text, text, (text,), (1,), 5, 240000, True)
    fixo = Fixo(1, "expense", "2026-11", "2027-04", (terms, Terms("2027-02", text, text, (), (), 8, 250000, False)))
    waits = Previsto(1, "2026-12", "expense", text, text, (text,), (1,), dt.date(2026, 12, 5), 240000, True, "waiting", None, None, None, None, False, False)
    return build_context(
        now=NOW, currency="BRL", user=User(1, "Ana"), users=[User(1, "Ana"), User(2, "Bruno")],
        categories=[{"name": text, "description": text, "uses": 1}], notes=[{"id": 1, "text": text}],
        transcript=transcript, transactions=[entry], latest=[entry],
        counterparties=[{"name": text, "entries": 1, "uses": [{"kind": "expense", "categories": [text], "entries": 1}]}],
        hints=["Attachment #1 is a file that was already sent before."],
        earlier=[{"at": NOW, "messages": transcript, "entries": [entry], "unanswered": True}],
        talk=[
            {"person": "Bruno", "text": text, "at": NOW, "state": state} for state in (None, "waiting", "handled", "failed")
        ] + [{"person": None, "text": text, "at": NOW, "state": None}],
        part=part_context(long, lines[2:]), pending=[pending, pending], pending_count=9, thread_id=1, answers=5,
        fixos=[Told(fixo, "2026-12", terms, ((waits, False), (waits, True)))], cards=[Cartao(1, text, 1, "Ana", (CardTerms("1900-01", 10, 17),), 1, text, (Digits("1234", "virtual", 1, "Ana"),))],
        contas=[Conta(1, 1, "Ana", Given(text, text, "checking", (1,), "0417", "83261-5", (text,)), (User(1, "Ana"),))],
        metas=[Meta(1, 1, text, 500000, dt.date(2027, 7, 31), 30000, 30000, "Ana"), Meta(2, 1, text, 500000, dt.date(2026, 7, 31), 0, 0, None)],
        savings=[Saving(1, 1, text, False, 30000, dt.date(2026, 12, 1), "12:30", 1, "Ana", 1, False, False, None, NOW, 1, False, 9)],
    )


def written_by_the_program(shown: str) -> list[str]:
    """The context without the text from outside: a run of lines after a bar is one mark, and
    what stands between quotes is left out."""
    assert shown.splitlines() == shown.split("\n"), "a line break that is not one of the program's"
    out: list[str] = []
    for line in shown.split("\n"):
        found = OUTSIDE.match(line)
        line = found[1] if found else STRING.sub('""', line)
        if not (line.endswith("|") and out and out[-1] == line):
            out.append(line)
    return out


def from_outside(shown: str) -> tuple[list[str], list[str]]:
    """The texts from outside, read back: the ones in lines of their own, and the ones in quotes."""
    blocks: list[str] = []
    strings: list[str] = []
    before = None
    for line in shown.split("\n"):
        found = OUTSIDE.match(line)
        if found is None:
            strings += [json.loads(one) for one in STRING.findall(line)]
        elif found[1] == before:
            blocks[-1] += "\n" + (found[2] or "")
        else:
            blocks.append(found[2] or "")
        before = found[1] if found else None
    return blocks, strings


HARMLESS = context("almoço")
BREAKS = ["\n", "\r", "\r\n", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"]


def hostile(seed: int) -> str:
    """Anything the program writes in a context, and every character that means something in it,
    in any order."""
    any_of = random.Random(seed)
    pieces = [*HARMLESS.split("\n"), *BREAKS * 4, *['"', '"""', "\\", "|", "| ", "12| ", "[", "]", " · ", "  ", "a"] * 4]
    return "x" + "".join(any_of.choice(pieces) for _ in range(any_of.randint(1, 25)))


@pytest.mark.parametrize("seed", range(150))
def test_what_the_program_writes_is_the_same_whatever_a_text_holds(seed):
    text = hostile(seed)
    shown = context(text)
    assert written_by_the_program(shown) == written_by_the_program(HARMLESS)
    # And nothing of it is lost: the model reads all of it, for what it is.
    blocks, strings = from_outside(shown)
    assert "\n".join(text.splitlines()) in blocks and text in strings


@pytest.mark.parametrize("pending", [False, True])
async def test_nor_can_it_in_what_the_router_is_asked(store, llm, ana, pending):
    async def asked(text: str) -> str:
        thread = await store.create_thread(ana.id)
        await store.add_message(kind="text", direction="in", user_id=ana.id, text=text, thread_id=thread)
        draft = {"counterparty": text, "categories": [text], "date": "2026-12-01"} if pending else None
        await store.add_question(thread, text, [text, text], user_id=ana.id, draft=draft)
        await store.rest_thread(thread, store.db.clock() + dt.timedelta(minutes=10))
        llm.route('{"kind": "request"}')
        place = await store.add_message(kind="text", direction="in", user_id=ana.id, text=text)
        await Router(store, llm).route(ana, Inbound(ana.id, text=text), place, store.db.clock())
        for one in await store.pending_entries():
            await store.discard_pending(one["id"], ana.id)
        await store.clear_thread(thread)
        return re.sub(r"\[\d+\]", "[n]", STRING.sub('""', llm.routed[-1]))

    for _ in range(3):  # until what was said before fills all the room it has
        harmless = await asked("almoço")
    for seed in range(20):
        assert await asked(hostile(seed)[:200]) == harmless


def extrato(text: str) -> str:
    """What the model is shown of an extrato, with `text` wherever a bank or a person wrote something."""
    day = dt.date(2026, 11, 5)
    one = Candidate(ToldOne(31, day, -4500, None), "expense", text, text, (text,), "pix", text, 1)
    known = Known(
        bank={1: text}, categories=[{"name": text, "slug": "x", "formerly": [], "description": text}], people=[text],
        habits=[{"name": text, "entries": 2, "uses": [{"kind": "expense", "categories": [text], "entries": 2}]}], notes=[text], expected=[(text, text)],
    )  # fmt: skip
    return part_of_extrato(Part((Item(Entered(12, day, -4590, 1), text, (one,)),), known))


@pytest.mark.parametrize("seed", range(50))
def test_nor_can_it_in_what_is_shown_of_an_extrato(seed):
    text = hostile(seed)
    shown = extrato(text)
    assert STRING.sub('""', shown) == STRING.sub('""', extrato("almoço")) and shown.splitlines() == shown.split("\n")
    assert from_outside(shown)[1].count(text) == 14


async def reading(text: str) -> list[str]:
    """What the model is shown while a file is told to be an extrato and read, with `text` in all that a bank or a person wrote."""
    shown: list[str] = []

    class Listens:
        async def classify(self, instructions, content):
            shown.append(content)
            return say('{"is": "other"}')

        async def chat(self, messages, tools, **more):
            shown.append(messages[1]["content"])
            return say("")

    llm, year, spent, day = Listens(), Year(None, None, dt.date(2026, 12, 2)), Spent(), dt.date(2026, 11, 5)
    conta = Conta(1, 1, None, Given(text, text, "checking", (1,), "0417", "83261-5"), (User(1, "Ana"),))
    await recognise(llm, [text], text, text, "Ana", [conta])
    await read_part(llm, next_part([Row(1, Place(row=1), f"05/11 {text} 8,00")], set(), set(), year), spent)
    await read_table(llm, [Row(n, Place(row=n), text, ("05/11/2026", text, "8,00"), 3) for n in (1, 2)], year, spent)
    await read_part(llm, next_part([Row(1, Place(row=1), f"05/11 {text} 8,00")], set(), set(), year), spent, card=True)
    await read_table(llm, [Row(n, Place(row=n), text, ("05/11/2026", text, "8,00"), 3) for n in (1, 2)], year, spent, card=True)
    with pytest.raises(ValueError):
        await which(llm, [Movimento(day, -800, text)], text, spent)
    return shown


@pytest.mark.parametrize("seed", range(30))
async def test_nor_can_it_while_a_file_is_read_into_an_extrato(seed):
    text = hostile(seed)[:100]
    for shown, harmless in zip(await reading(text), await reading("almoço"), strict=True):
        assert written_by_the_program(shown) == written_by_the_program(harmless)
