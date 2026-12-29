"""The hour of a lançamento, when it is known (#47): it has one only when somebody gave it, a document says it,
or it happened when the message was written. The upgrade is in test_migrations.py, and how the
details and the form look without one in test_browser_list.py."""

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

from __future__ import annotations

import pytest

from tests.helpers import say, use
from tests.pdfs import pdf
from tests.test_adding import added, sent
from tests.test_documents import PURCHASE, statement
from tests.test_entries import corrected, opened
from tests.test_files import send
from tests.test_fixos import confirm, go_to, make
from tests.test_parcelas import FRIDGE, casa, tool  # noqa: F401 - the fixture too
from tests.test_recorded import LUNCH, ana, tells  # noqa: F401 - a fixture too


async def happened(phone, number: int = 1) -> tuple[str, str | None]:
    """-> the day and the hour in the details."""
    detail = await opened(phone, number)
    return detail["entry"]["date"], detail["time"]


def record(**more):
    return use(("record_transaction", LUNCH | more))


# --- told in the conversa ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "given", "expected"),
    [
        ("paguei 45 no almoço", {}, ("2026-12-01", "12:00")),
        ("hoje paguei 45 no almoço", {"date": "2026-12-01"}, ("2026-12-01", "12:00")),
        ("ontem paguei 45 no almoço", {"date": "2026-11-30"}, ("2026-11-30", None)),
        ("ontem às 20h paguei 45", {"date": "2026-11-30", "time": "20:00"}, ("2026-11-30", "20:00")),
        ("paguei 45 às 8h", {"time": "08:00"}, ("2026-12-01", "08:00")),
        ("meia-noite em ponto", {"time": "00:00"}, ("2026-12-01", "00:00")),
        ("amanhã cai o aluguel", {"date": "2026-12-02"}, ("2026-12-02", None)),
    ],
)
async def test_the_hour_is_the_one_of_the_message_only_on_the_day_of_the_message(casa, ana, text, given, expected):
    await tells(casa, ana, text, record(**given), say("-"))
    assert await happened(ana) == expected


@pytest.mark.parametrize(
    ("known", "answer", "expected"),
    [
        ({}, {}, ("2026-12-01", "12:00")),  # it happened when it was told
        ({"date": "2026-11-30"}, {}, ("2026-11-30", None)),
        ({"date": "2026-11-30", "time": "20:00"}, {}, ("2026-11-30", "20:00")),
        ({"date": "2026-11-30"}, {"time": "20:00"}, ("2026-11-30", "20:00")),
        ({}, {"date": "2026-12-03"}, ("2026-12-03", None)),  # the day of the answer is not the one of the message
    ],
)
async def test_what_waited_as_pending_has_the_hour_it_was_told_or_none(casa, ana, known, answer, expected):
    entry = {"kind": "expense", "amount": 45, "counterparty": "Sabor Mineiro"} | known
    await tells(casa, ana, "45 no Sabor Mineiro", use(("ask_question", {"question": "Foi de quê?", "options": ["Restaurantes", "Mercado"], "entry": entry})))
    casa.pass_time(days=2, hours=3)
    await tells(casa, ana, "os 45 do Sabor Mineiro foram almoço", record(pending=1, **answer), say("-"))
    assert await happened(ana) == expected


# --- the lines of a document ---------------------------------------------------------------------------


async def test_the_lines_of_a_statement_have_their_day_and_no_hour_unless_one_is_printed(casa, ana):
    casa.now = casa.now.replace(day=5)  # the day of line 4 and line 32, which is no reason to give them an hour

    async def reads(messages):
        if len(messages) > 2:
            return say("✅ Registrei a fatura, Ana.")
        lines = messages[1]["content"].split("# Lines to handle now")[1].splitlines()[1:]
        calls = []
        for line in lines:
            if found := PURCHASE.match(line.replace("/12", "/11")):
                number, day, shop, amount = found.groups()
                hour = {"printed_time": "08:15"} if number == "7" else {}
                calls.append(("record_transaction", {
                    "kind": "expense", "amount": amount, "description": shop.title(), "counterparty": shop.title(),
                    "category": "Mercado", "method": "credit_card", "lines": number, "printed_date": f"2026-12-{day}", **hour,
                }))
        return use(*calls)

    casa.llm.respond = reads
    december = [[line.replace("/11", "/12") for line in page] for page in statement(60)]
    await send(ana, pdf(december), text="@nheww fatura")
    await casa.engine.idle()
    entries = [await happened(ana, number) for number in range(1, 61)]
    assert {hour for number, (_, hour) in enumerate(entries, 1) if number != 7} == {None}
    assert entries[6] == ("2026-12-08", "08:15") and entries[3] == ("2026-12-05", None)


async def test_a_line_whose_day_the_model_leaves_out_does_not_get_that_of_the_message(casa, ana):
    async def reads(messages):
        if len(messages) > 2 and '"ok": true' in messages[-1]["content"]:
            return say("✅ Registrei.")
        lines = [found[1] for found in map(PURCHASE.match, messages[1]["content"].splitlines()) if found]
        of = {"kind": "expense", "category": "Mercado", "method": "credit_card"}
        day = {"printed_date": "2026-11-03"} if len(messages) > 2 else {}
        return use(*(("record_transaction", of | day | {"lines": one, "amount": one, "description": f"Loja {one}", "counterparty": f"Loja {one}"}) for one in lines))

    casa.llm.respond = reads
    await send(ana, pdf(statement(60)), text="@nheww fatura")
    await casa.engine.idle()
    assert {await happened(ana, number) for number in range(1, 61)} == {("2026-11-03", None)}


# --- in parcelas -----------------------------------------------------------------------------------


async def hours(phone, number: int = 1) -> list[tuple[str, str | None]]:
    return [await happened(phone, one["number"]) for one in (await opened(phone, number, whole=True))["purchase"]]


@pytest.mark.parametrize(
    ("given", "hour"),
    [({}, "12:00"), ({"date": "2026-11-20"}, None), ({"date": "2026-11-20", "time": "20:00"}, "20:00"), ({"purchase_date": "2026-11-20"}, None), ({"installments_left": 3, "amount_is": "total"}, None)],
)
async def test_every_parcela_keeps_its_day_and_has_the_hour_of_the_purchase(casa, ana, given, hour):
    assert (await tool(casa, "record_transaction", **FRIDGE | {"installments": 4} | given))["ok"]
    found = await hours(ana)
    assert {one for _, one in found} == {hour} and len({day for day, _ in found}) == len(found) >= 3
    # Those that a correction adds are like the others.
    first = (await opened(ana, 1, whole=True))["entry"]
    if "installments_left" not in given:
        assert (await corrected(ana, first, whole=True, installments=6)).status_code == 200
        assert [one for _, one in await hours(ana)] == [hour] * 6


async def test_a_parcela_that_joins_its_purchase_has_the_hour_of_the_purchase(casa, ana):
    one = FRIDGE | {"amount": 300, "amount_is": "each"}
    assert (await tool(casa, "record_transaction", **one, installment=3, time="20:00"))["ok"]
    casa.pass_time(days=31)
    assert (await tool(casa, "record_transaction", **one, installment=4, date="2027-01-01"))["ok"]
    assert await hours(ana) == [("2026-12-01", "20:00"), ("2027-01-01", "20:00")]


# --- correcting -----------------------------------------------------------------------------------


async def test_in_the_conversa_only_what_is_named_changes(casa, ana):
    await tells(casa, ana, "ontem almocei, 45", record(date="2026-11-30"), say("-"))

    async def fix(text: str, **fields) -> tuple[str, str | None]:
        await tells(casa, ana, text, use(("update_transaction", {"transaction_id": 1, **fields})), say("✅ Corrigi."))
        return await happened(ana)

    assert await fix("foi anteontem", date="2026-11-29") == ("2026-11-29", None)
    assert await fix("foi às 20h", time="20:00") == ("2026-11-29", "20:00")
    assert await fix("foi ontem", date="2026-11-30") == ("2026-11-30", "20:00")
    assert await fix("não sei a que horas foi", time="none") == ("2026-11-30", None)
    changes = [[tuple(change.values()) for change in one["changes"]] for one in (await opened(ana))["history"]]
    assert changes == [
        [],
        [("Data", "30/11/2026", "29/11/2026")],
        [("Hora", None, "20:00")],
        [("Data", "29/11/2026", "30/11/2026")],
        [("Hora", "20:00", None)],
    ]


async def test_the_form_begins_with_now_and_may_leave_the_hour_empty(casa, ana):
    offered = (await ana.get("/api/choices")).json()
    assert (offered["today"], offered["now"]) == ("2026-12-01", "12:00")
    assert (await added(ana, time="19:30"))["time"] == "19:30"
    assert (await added(ana, amount="46", time=""))["time"] is None
    assert (await added(ana, amount="47", date="2026-11-30", time="08:05"))["time"] == "08:05"


async def test_the_form_corrects_gives_and_takes_away_the_hour(casa, ana):
    detail = await added(ana, date="2026-11-30", time="")
    for typed, shown in (("20:00", "20:00"), ("", None), ("08:05", "08:05")):
        answer = await corrected(ana, detail["entry"], time=typed)
        assert answer.status_code == 200, answer.text
        detail = answer.json()
        assert (detail["entry"]["date"], detail["time"]) == ("2026-11-30", shown)
    moved = (await corrected(ana, detail["entry"], date="2026-11-28")).json()
    assert (moved["entry"]["date"], moved["time"]) == ("2026-11-28", "08:05")
    assert [tuple(one["changes"][0].values()) for one in moved["history"][1:]] == [
        ("Hora", None, "20:00"), ("Hora", "20:00", None), ("Hora", None, "08:05"), ("Data", "30/11/2026", "28/11/2026"),
    ]


@pytest.mark.parametrize("typed", ["25:00", "8h", "20:00:00-03:00", "2000"])
async def test_an_hour_that_is_none_is_refused_beside_its_field(casa, ana, typed):
    expected = {"field": "time", "error": "Confira a hora."}
    refused = await sent(ana, time=typed)
    assert (refused.status_code, refused.json()) == (422, expected)
    refused = await corrected(ana, (await added(ana))["entry"], time=typed)
    assert (refused.status_code, refused.json()) == (422, expected)


# --- asking ----------------------------------------------------------------------------------------


async def test_a_question_about_hours_can_count_the_known_ones_and_say_how_many_have_none(casa, ana):
    for amount, hour in (("10", "20:30"), ("20", ""), ("30", "08:00"), ("40", "")):
        await added(ana, amount=amount, time=hour)
    sql = "SELECT sum(CASE WHEN time >= '18:00' THEN spent END), sum(time IS NULL) FROM ledger"
    assert (await tool(casa, "query_ledger", sql=sql))["rows"] == [[10.0, 2]]
    rows = (await tool(casa, "query_ledger", sql="SELECT time FROM ledger ORDER BY amount"))["rows"]
    assert rows == [["20:30"], [None], ["08:00"], [None]]


async def test_what_has_an_hour_comes_before_what_has_none_on_the_same_day(casa, ana):
    for amount, date, hour in (("1", "2026-11-30", "08:00"), ("2", "2026-11-30", ""), ("3", "2026-11-30", "20:00"), ("4", "2026-11-29", "")):
        await added(ana, amount=amount, date=date, time=hour)
    found = (await tool(casa, "find_transactions"))["transactions"]
    assert [one["time"] for one in found] == ["20:00", "08:00", None, None]
    assert [one["id"] for one in found] == [3, 1, 2, 4]


async def test_nheww_is_not_shown_an_hour_that_nobody_gave(casa, ana):
    await tells(casa, ana, "ontem almocei, 45", record(date="2026-11-30"), say("-"))
    await tells(casa, ana, "e o almoço?", say("-"))
    context = casa.llm.requests[-1][1]["content"]
    assert "2026-11-30, hour not known" in context and "None" not in context


# --- a previsto --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("day", "expected"), [("2026-12-05", ("2026-12-05", "12:00")), ("2026-12-08", ("2026-12-05", None))])
async def test_a_previsto_has_the_hour_of_the_tap_only_on_its_day(casa, ana, day, expected):
    rent = await make(ana)
    await go_to(casa, day)
    assert (await confirm(ana, rent)).status_code == 204
    assert await happened(ana) == expected
