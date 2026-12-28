"""When a lançamento was recorded, apart from when it happened (#46): the moment nheww put it in the
ledger, which nobody gives and nothing changes. How it looks is in test_browser.py, and
the upgrade in test_migrations.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from nheww.tools import RunState, Toolbox
from tests.helpers import say, use
from tests.pdfs import pdf
from tests.phones import write
from tests.test_adding import sent
from tests.test_documents import careful, statement
from tests.test_entries import opened
from tests.test_files import send
from tests.test_painel import painel
from tests.test_parcelas import FRIDGE, casa  # noqa: F401 - the fixture too
from tests.test_parcelas import tool as tool_

LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}


@pytest.fixture
async def ana(casa):
    return await casa.logged_in()  # it is 1 December 2026, noon in the casa


async def tells(casa, phone, text: str, *turns) -> None:
    casa.llm.queue(*turns)
    casa.sent = getattr(casa, "sent", 0) + 1
    assert (await write(phone, f"@nheww {text}", f"recorded-{casa.sent}")).status_code == 201
    await casa.engine.idle()
    assert not casa.llm.script


async def recorded(phone, number: int = 1, whole: bool = False) -> tuple[str, str]:
    """-> the day it happened, and the moment it was recorded."""
    detail = await opened(phone, number, whole=whole)
    return detail["entry"]["date"], detail["recorded_at"]


async def test_it_is_the_moment_of_saving_whatever_day_it_is_about(casa, ana):
    await tells(casa, ana, "ontem almocei no Sabor Mineiro, 45", use(("record_transaction", LUNCH | {"date": "2026-11-30"})), say("-"))
    assert await recorded(ana) == ("2026-11-30", "2026-12-01T15:00:00Z")


async def test_a_message_that_waited_in_the_queue_is_recorded_when_nheww_gets_to_it(casa, ana):
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await write(ana, "@nheww almoço 45 no Sabor Mineiro", "late")
    casa.now = datetime(2026, 12, 2, 4, 0, tzinfo=UTC)  # one in the morning of the next day
    await casa.engine.idle()
    assert await recorded(ana) == ("2026-12-01", "2026-12-02T04:00:00Z")


async def test_what_was_pending_happened_when_it_was_told_and_is_recorded_when_it_is_completed(casa, ana):
    known = {"kind": "expense", "amount": 45, "counterparty": "Sabor Mineiro", "method": "pix"}
    await tells(casa, ana, "pix de 45 no Sabor Mineiro", use(("ask_question", {"question": "Foi de quê?", "options": ["Almoço"], "entry": known})))
    question = (await ana.get("/api/conversa")).json()["items"][-1]["question"]["id"]
    casa.pass_time(days=2)
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    await ana.post("/api/conversa/answer", json={"question": question, "option": 0})
    await casa.engine.idle()
    assert await recorded(ana) == ("2026-12-01", "2026-12-03T15:00:00Z")


async def test_every_line_of_a_document_is_recorded_when_nheww_reads_it(casa, ana):
    casa.llm.respond = careful
    await send(ana, pdf(statement(60)), text="@nheww fatura")
    casa.pass_time(hours=2)
    await casa.engine.idle()
    entries = [await recorded(ana, number) for number in range(1, 61)]
    assert {moment for _, moment in entries} == {"2026-12-01T17:00:00Z"} and len({day for day, _ in entries}) == 28


async def test_what_the_form_adds_is_recorded_when_it_is_saved_and_the_form_cannot_say_otherwise(casa, ana):
    for name in ("recorded_at", "input_at"):
        assert (await sent(ana, **{name: "2026-11-01T12:00:00Z"})).status_code == 422
    assert (await sent(ana, date="2026-11-20")).status_code == 201
    assert await recorded(ana) == ("2026-11-20", "2026-12-01T15:00:00Z")


async def test_nothing_that_is_done_to_it_later_changes_it(casa, ana):
    await sent(ana)
    was = (await recorded(ana))[1]
    casa.pass_time(days=1)

    async def revision() -> int:
        return (await opened(ana, 1))["entry"]["revision"]

    edit = {"revision": await revision(), "date": "2026-11-28", "amount": "50"}
    assert (await ana.patch("/api/entries/1", json=edit)).status_code == 200
    for name in ("recorded_at", "input_at"):
        assert (await ana.patch("/api/entries/1", json={"revision": await revision(), name: "2026-11-01T12:00:00Z"})).status_code == 422
    await tells(casa, ana, "o almoço foi 54, às 20h", use(("update_transaction", {"transaction_id": 1, "amount": 54, "time": "20:00"})), say("✅ Corrigi."))
    assert await recorded(ana) == ("2026-11-28", was)
    assert (await ana.post("/api/entries/1/exclude", json={"revision": await revision()})).status_code == 200
    assert (await recorded(ana))[1] == was
    assert (await ana.post("/api/entries/1/restore")).status_code == 200
    assert await recorded(ana) == ("2026-11-28", was)


async def test_no_tool_takes_it(casa, ana):
    [person, *_] = people = await casa.store.people()
    run = RunState(await casa.store.create_thread(person.id), person, casa.now)
    for offered in Toolbox(casa.store, casa.engine.settings, run, people).schemas:
        given = json.dumps(offered["function"]["parameters"])
        assert "recorded_at" not in given and "input_at" not in given
    refused = await tool_(casa, "record_transaction", **LUNCH, recorded_at="2026-11-01 12:00")
    assert refused["ok"] is False


# --- in parcelas -----------------------------------------------------------------------------------


async def moments(phone, number: int = 1) -> set[str]:
    parcelas = (await opened(phone, number, whole=True))["purchase"]
    return {(await recorded(phone, one["number"]))[1] for one in parcelas} | {(await recorded(phone, number, whole=True))[1]}


async def test_a_purchase_in_parcelas_has_one_moment_also_when_it_gets_more_of_them(casa, ana):
    await tells(casa, ana, "geladeira 3.000 em 10x", use(("record_transaction", FRIDGE)), say("-"))
    assert await moments(ana) == {"2026-12-01T15:00:00Z"}
    casa.pass_time(days=3)
    revision = (await opened(ana, 1, whole=True))["entry"]["revision"]
    changed = await ana.patch("/api/entries/1", json={"revision": revision, "whole": True, "installments": 12})
    assert changed.status_code == 200 and len(changed.json()["purchase"]) == 12
    assert await moments(ana) == {"2026-12-01T15:00:00Z"}


async def test_a_parcela_that_joins_its_purchase_later_has_the_moment_of_the_purchase(casa, ana):
    one = FRIDGE | {"amount": 300, "installment": 3, "amount_is": "each", "date": "2026-12-01"}
    assert (await tool_(casa, "record_transaction", **one))["ok"]
    casa.pass_time(days=31)
    assert (await tool_(casa, "record_transaction", **one | {"installment": 4, "date": "2027-01-01"}))["ok"]
    assert len((await opened(ana, 1, whole=True))["purchase"]) == 2
    assert await moments(ana) == {"2026-12-01T15:00:00Z"}


# --- asking ----------------------------------------------------------------------------------------


async def test_what_was_recorded_yesterday_is_not_what_was_spent_yesterday(casa, ana):
    casa.now = datetime(2026, 12, 2, 2, 30, tzinfo=UTC)  # 23:30 of the 1st in the casa
    await sent(ana, date="2026-11-20", amount="10")
    casa.now = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
    await sent(ana, date="2026-12-01", amount="20")

    async def asked(where: str) -> list:
        return (await tool_(casa, "query_ledger", sql=f"SELECT amount FROM ledger WHERE {where}"))["rows"]

    assert await asked("date(recorded_at) = date(today(), '-1 day')") == [[10.0]]
    assert await asked("occurred_on = date(today(), '-1 day')") == [[20.0]]
    [[moment]] = (await tool_(casa, "query_ledger", sql="SELECT recorded_at FROM ledger WHERE amount = 10"))["rows"]
    assert moment == "2026-12-01 23:30:00"  # on the casa's clock, as everything in the ledger
    looked = await tool_(casa, "find_transactions", date_to="2026-11-30")
    assert [one["recorded_at"] for one in looked["transactions"]] == ["2026-12-01 23:30"]


async def test_the_painel_counts_by_when_things_happened(casa, ana):
    await sent(ana, date="2026-11-20", amount="10")
    spent = {month: (await painel(ana, month))["spending"] for month in ("2026-11", "2026-12")}
    assert spent == {"2026-11": "10,00", "2026-12": "0,00"}


async def test_what_a_phone_delivers_late_happened_when_it_was_written_and_is_recorded_now(casa, ana):
    casa.pass_time(days=1)
    casa.llm.queue(use(("record_transaction", LUNCH)), say("-"))
    made = {"nheww-made-at": str(round((casa.now.timestamp() - 86000) * 1000)), "nheww-clock": str(round(casa.now.timestamp() * 1000))}
    await ana.post("/api/conversa", json={"key": "message-late", "text": "@nheww almoço 45 no Sabor Mineiro"}, headers=made)
    await casa.engine.idle()
    assert await recorded(ana) == ("2026-12-01", "2026-12-02T15:00:00Z")
