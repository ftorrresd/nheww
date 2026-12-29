"""The day and hour of a receipt are those of the lançamento, on the casa's clock (#48).

Tried as phones would, over HTTP, with a scripted model and a clock the test moves. The casa here is in
Manaus, one hour behind Brasília, unless a test says otherwise. What another app shares arrives as any
file does: without a word, or with the note the person wrote."""

from __future__ import annotations

from datetime import datetime

import pytest

from tests.helpers import FakeLLM, say, use
from tests.over_http import ana  # noqa: F401 - fixtures
from tests.pdfs import pdf
from tests.phones import PASSWORD, Casa
from tests.pictures import receipt
from tests.test_files import upload

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

PIX = {"kind": "expense", "amount": 45, "description": "Almoço", "category": "Restaurantes", "counterparty": "Sabor Mineiro", "method": "pix", "receipt": 1}
BRASILIA = "horário de Brasília"
FILES = {"picture": receipt(), "pdf": pdf([["Comprovante de Pix", "Sabor Mineiro", "R$ 45,00"]])}


def at(text: str, offset: str = "-04:00") -> datetime:
    return datetime.fromisoformat(text + offset)


async def casa_in(path, timezone: str) -> Casa:
    casa = Casa(path / "nheww.db")
    casa.llm, casa.timezone = FakeLLM(), timezone
    casa.now = at("2026-11-30T08:00")
    await casa.start()
    for name in ("Ana", "Bruno"):
        await casa.identity.set_login(name, PASSWORD)
    return casa


@pytest.fixture
async def casa(tmp_path):
    casa = await casa_in(tmp_path, "America/Manaus")
    yield casa
    await casa.stop()


def record(**more):
    return use(("record_transaction", PIX | more))


async def send(casa: Casa, phone, text: str, *turns, file: bytes | None = None, made: datetime | None = None) -> None:
    """A message with a file, and nheww deals with it."""
    casa.llm.queue(*turns)
    files = [{"file": (await upload(phone, file)).json()["file"]}] if file else []
    headers = {}
    if made:
        headers = {name: str(round(one.timestamp() * 1000)) for name, one in (("nheww-made-at", made), ("nheww-clock", casa.now))}
    key = f"message-{len(casa.llm.requests)}"
    answer = await phone.post("/api/conversa", json={"key": key, "text": text, "files": files}, headers=headers)
    assert answer.status_code == 201, answer.text
    await casa.engine.idle()


async def happened(casa: Casa) -> list[tuple[str, str]]:
    found = await casa.store.find_transactions()
    return [(one["date"], one["time"]) for one in sorted(found, key=lambda one: one["id"])]


def refusal(casa: Casa) -> dict:
    return casa.llm.tool_results()[-1]


# --- the clock of the receipt ---------------------------------------------------------------------


@pytest.mark.parametrize("file", FILES)
@pytest.mark.parametrize("text", ["", "almoço de hoje"])  # shared from another app, or with words
async def test_a_receipt_that_says_its_zone_is_put_on_the_clock_of_the_casa(casa, ana, file, text):
    casa.now = at("2026-11-30T18:00")
    said = {"date": "2026-11-30"} if text else {}
    await send(casa, ana, text, record(printed_date="2026-11-30", printed_time="14:35", printed_zone=BRASILIA, **said), say("-"), file=FILES[file])
    assert await happened(casa) == [("2026-11-30", "13:35")]


@pytest.mark.parametrize(
    ("zone", "hour"),
    [("-03:00", "13:35"), ("GMT-3", "13:35"), ("UTC−03:00", "13:35"), ("Horário oficial de Brasília (UTC-3)", "13:35"), ("horário de Rio Branco", "15:35"), ("horário de Manaus", "14:35"), ("not shown", "14:35")],
)
async def test_a_zone_may_be_written_in_many_ways(casa, ana, zone, hour):
    casa.now = at("2026-11-30T18:00")
    await send(casa, ana, "", record(printed_date="2026-11-30", printed_time="14:35", printed_zone=zone), say("-"), file=FILES["pdf"])
    assert await happened(casa) == [("2026-11-30", hour)]


async def test_an_offset_passed_with_the_hour_counts_too(casa, ana):
    casa.now = at("2026-11-30T18:00")
    await send(casa, ana, "", record(printed_date="2026-11-30", printed_time="14:35-03:00"), say("-"), file=FILES["pdf"])
    assert await happened(casa) == [("2026-11-30", "13:35")]


async def test_what_is_no_zone_is_not_guessed(casa, ana):
    casa.now = at("2026-11-30T18:00")
    printed = {"printed_date": "2026-11-30", "printed_time": "14:35"}
    await send(casa, ana, "", record(**printed, printed_zone="Banco Serra"), record(**printed), say("-"), file=FILES["pdf"])
    assert await happened(casa) == [("2026-11-30", "14:35")]


@pytest.mark.parametrize(
    ("written", "printed", "expected"),
    [
        ("2026-11-30T13:36", "14:35", "13:35"),  # nobody sends a receipt before the payment
        ("2026-11-30T13:35", "14:35", "13:35"),  # the whole difference
        ("2026-11-30T13:34", "14:35", "14:35"),  # more than it: something else is wrong
        ("2026-11-30T14:35", "14:35", "14:35"),  # not later than the message
        ("2026-11-30T14:50", "14:35", "14:35"),  # it may be: nobody can tell
    ],
)
async def test_a_receipt_a_little_ahead_of_its_message_is_in_the_time_of_brasilia(casa, ana, written, printed, expected):
    casa.now = at("2026-12-02T09:00")  # however late the message comes
    await send(casa, ana, "", record(printed_date="2026-11-30", printed_time=printed), say("-"), file=FILES["pdf"], made=at(written))
    assert await happened(casa) == [("2026-11-30", expected)]


@pytest.mark.parametrize("zone", [BRASILIA, None])
@pytest.mark.parametrize("said", [{}, {"date": "2026-11-30"}, {"date": "2026-12-01"}])  # "hoje", or the day read off it
async def test_a_payment_near_midnight_has_the_day_it_was_at_home(casa, ana, zone, said):
    casa.now = at("2026-11-30T23:25")
    await send(casa, ana, "jantar de hoje", record(printed_date="2026-12-01", printed_time="00:20", printed_zone=zone, **said), say("-"), file=FILES["pdf"])
    assert await happened(casa) == [("2026-11-30", "23:20")]
    assert (await ana.get("/api/painel?period=2026-11")).json()["spending"] == "45,00"


async def test_a_day_that_only_began_in_brasilia_is_today_at_home(casa, ana):
    casa.now = at("2026-11-30T23:25")
    await send(casa, ana, "jantar de hoje", record(date="2026-11-30", printed_date="2026-12-01"), say("-"), file=FILES["pdf"])
    assert (await happened(casa))[0][0] == "2026-11-30"


async def test_in_a_casa_on_the_time_of_brasilia_a_receipt_is_taken_as_printed(tmp_path):
    casa = await casa_in(tmp_path, "America/Sao_Paulo")
    try:
        ana = await casa.logged_in("Ana")
        casa.now = at("2026-11-30T14:00", "-03:00")
        await send(casa, ana, "", record(printed_date="2026-11-30", printed_time="14:35"), say("-"), file=FILES["pdf"])
        await send(casa, ana, "", record(printed_date="2026-11-30", printed_time="14:20", printed_zone=BRASILIA, amount=50, receipt=2), say("-"), file=FILES["pdf"])
        assert await happened(casa) == [("2026-11-30", "14:35"), ("2026-11-30", "14:20")]
    finally:
        await casa.stop()


# --- what is said and what is printed ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ({"date": "2026-11-29", "printed_date": "2026-11-29", "printed_time": "20:14"}, ("2026-11-29", "20:14")),
        ({"date": "2026-11-29", "printed_time": "20:14"}, ("2026-11-29", "20:14")),
        ({"date": "2026-11-29", "printed_time": "20:14", "printed_zone": BRASILIA}, ("2026-11-29", "19:14")),
        ({"time": "20:00", "printed_date": "2026-11-29"}, ("2026-11-29", "20:00")),
        ({"time": "20:00", "printed_date": "2026-11-29", "printed_time": "20:14"}, ("2026-11-29", "20:00")),
        ({"printed_time": "10:14", "printed_zone": BRASILIA}, ("2026-11-30", "09:14")),
        # Read off the receipt by whoever said it.
        ({"date": "2026-11-29", "time": "20:14", "printed_date": "2026-11-29", "printed_time": "20:14", "printed_zone": BRASILIA}, ("2026-11-29", "19:14")),
    ],
)
async def test_what_is_said_and_what_is_printed_complete_each_other(casa, ana, given, expected):
    await send(casa, ana, "o jantar", record(**given), say("-"), file=FILES["pdf"])
    assert await happened(casa) == [expected]


# --- when they give different days ------------------------------------------------------------------

DIFFERENT = {"date": "2026-11-29", "printed_date": "2026-11-28", "printed_time": "20:14"}


def ask(pending: int | None = None, **entry):
    known = {name: value for name, value in PIX.items() if name != "receipt"}
    return use(("ask_question", {"question": "O comprovante é de 28/11, e não de ontem. Que dia está certo, Ana?", "entry": known | DIFFERENT | entry, "pending": pending}))


async def tap(casa: Casa, phone, question: int, option: int, *turns) -> None:
    casa.llm.queue(*turns)
    answer = await phone.post("/api/conversa/answer", json={"question": question, "option": option})
    assert answer.status_code == 200, answer.text
    await casa.engine.idle()


async def waiting(phone) -> dict:
    items = (await phone.get("/api/conversa")).json()["items"]
    return next(item for item in items if item["pending"])


@pytest.mark.parametrize("file", FILES)
@pytest.mark.parametrize(("option", "expected"), [(0, ("2026-11-29", None)), (1, ("2026-11-28", "20:14"))])
async def test_when_the_receipt_is_of_another_day_one_tap_says_which(casa, ana, file, option, expected):
    casa.now = at("2026-11-30T08:00")
    await send(casa, ana, "almoço de ontem", record(**DIFFERENT), ask(), file=FILES[file])
    refused = refusal(casa)
    assert refused["status"] == "days_differ" and (refused["said"], refused["printed"]) == ("2026-11-29", "2026-11-28")
    assert await happened(casa) == []
    line = await waiting(ana)
    assert line["question"]["options"] == ["29/11", "28/11"] and line["pending"]["date"] is None

    # Whatever the model passes again of what is printed, the person has chosen.
    casa.now = at("2026-12-02T10:00")
    await tap(casa, ana, line["question"]["id"], option, record(pending=1, **DIFFERENT), say("-"))
    assert await happened(casa) == [expected]


async def test_the_day_is_chosen_in_words_too_and_may_be_neither(casa, ana):
    await send(casa, ana, "almoço de ontem", record(**DIFFERENT), ask(), file=FILES["pdf"])
    await send(casa, ana, "nenhum, foi dia 27", record(pending=1, **DIFFERENT | {"date": "2026-11-27"}), say("-"))
    assert [day for day, _ in await happened(casa)] == ["2026-11-27"]


async def test_the_day_stays_in_doubt_until_it_is_said(casa, ana):
    await send(casa, ana, "almoço de ontem", record(**DIFFERENT), ask(), file=FILES["pdf"])
    known = {name: value for name, value in PIX.items() if name != "receipt"}
    await send(casa, ana, "foi no Sabor Mineiro", use(("record_transaction", known | {"pending": 1})), say("Qual dos dois dias, Ana?"))
    assert "day" in refusal(casa)["error"] and await happened(casa) == []


@pytest.mark.parametrize("again", [DIFFERENT, {"printed_date": "2026-11-28", "printed_time": "20:14"}, {}])
async def test_a_day_that_was_chosen_stays_while_something_else_is_missing(casa, ana, again):
    where = use(("ask_question", {"question": "E onde foi?", "pending": 1, "entry": {"kind": "expense"}}))
    await send(casa, ana, "almoço de ontem", ask(counterparty=None), file=FILES["pdf"])
    line = await waiting(ana)
    assert line["question"]["options"] == ["29/11", "28/11"]  # also when the model asks at once
    await tap(casa, ana, line["question"]["id"], 1, where)
    line = await waiting(ana)
    assert line["pending"]["date"] == "2026-11-28" and line["question"]["options"] == []
    await send(casa, ana, "no Sabor Mineiro", record(pending=1, **again), say("-"))
    assert await happened(casa) == [("2026-11-28", "20:14")]


async def test_a_day_that_was_said_and_a_receipt_that_comes_with_the_answer_are_compared_too(casa, ana):
    where = use(("ask_question", {"question": "Onde foi?", "entry": {"kind": "expense", "amount": 45, "date": "2026-11-29"}}))
    await send(casa, ana, "paguei 45 ontem", where)
    await send(casa, ana, "está aqui", record(pending=1, printed_date="2026-11-28"), ask(pending=1), file=FILES["pdf"])
    assert refusal(casa)["status"] == "days_differ" and await happened(casa) == []
    assert (await waiting(ana))["question"]["options"] == ["29/11", "28/11"]


async def test_a_correction_counts_whatever_the_receipt_says(casa, ana):
    printed = {"printed_date": "2026-11-28", "printed_time": "20:14"}
    await send(casa, ana, "", record(**printed), say("-"), file=FILES["pdf"])
    fix = use(("update_transaction", {"transaction_id": 1, "date": "2026-11-29", **printed}))
    await send(casa, ana, "nheww, esse almoço foi ontem", fix, say("✅ Pronto, Ana: agora está em 29/11."))
    assert await happened(casa) == [("2026-11-29", "20:14")]
    fix = use(("update_transaction", {"transaction_id": 1, "time": "21:00"}))
    await send(casa, ana, "nheww, foi às 21h", fix, say("✅ Pronto, Ana: agora está às 21h."))
    assert await happened(casa) == [("2026-11-29", "21:00")]


async def test_the_hour_of_a_receipt_that_comes_after_is_converted_too(casa, ana):
    await send(casa, ana, "paguei 45 no almoço no Sabor Mineiro, pix", use(("record_transaction", {k: v for k, v in PIX.items() if k != "receipt"})), say("-"))
    fix = use(("update_transaction", {"transaction_id": 1, "printed_time": "07:35", "printed_zone": BRASILIA}))
    # With a file, only an entry that the person names by its number is corrected (test_orders_in_files.py).
    await send(casa, ana, "nheww, o comprovante do #1", fix, say("✅ Pronto, Ana: agora está às 6h35."), file=FILES["pdf"])
    assert await happened(casa) == [("2026-11-30", "06:35")]


async def test_a_long_document_of_another_day_leaves_the_question_for_the_end(casa, ana):
    """Nobody can be asked while it is read: the line waits for the person."""
    bill = pdf([["Sabor Mineiro 45,00 28/11", *(f"Regra {n}" for n in range(60))]])
    aside = use(("set_lines_aside", {"lines": "1", "reason": "needs_person", "note": "o dia"}), ("set_lines_aside", {"lines": "2-50", "reason": "not_an_entry"}))
    rest = use(("set_lines_aside", {"lines": "51-61", "reason": "not_an_entry"}))
    casa.llm.queue(record(**DIFFERENT, lines="1"), aside, say("ok"), rest, say("ok"))
    await send(casa, ana, "tudo de ontem", use(("ask_question", {"question": "Foi em 29/11 ou em 28/11, Ana?", "options": ["29/11", "28/11"]})), file=bill)
    assert "needs_person" in casa.llm.tool_results(1)[-1]["hint"]
    line = (await ana.get("/api/conversa")).json()["items"][-1]
    await tap(casa, ana, line["question"]["id"], 0, record(**DIFFERENT, lines="1"), say("-"))
    assert [day for day, _ in await happened(casa)] == ["2026-11-29"]


STATEMENT = pdf([["03/03 Posto Boa Rota 45,00", "07/03 Sabor Mineiro 45,00", "Loja sem data 45,00", *(f"Regra {n}" for n in range(57))]])


@pytest.mark.parametrize("given", [{}, {"printed_date": "2026-03-07"}, {"date": "2026-03-07"}])  # none, or that of the next line
async def test_the_day_of_a_line_is_one_that_the_line_prints(casa, ana, given):
    rest = use(("set_lines_aside", {"lines": "2-50", "reason": "not_an_entry"}))
    last = use(("set_lines_aside", {"lines": "51-60", "reason": "not_an_entry"}))
    right = record(printed_date="2026-03-03", lines="1")
    await send(casa, ana, "", record(**given, lines="1"), right, rest, say("ok"), last, say("ok"), say("-"), file=STATEMENT)
    assert "03/03" in casa.llm.tool_results(1)[-1]["error"]
    assert [day for day, _ in await happened(casa)] == ["2026-03-03"]


async def test_a_line_is_sent_back_once_and_one_without_a_day_never(casa, ana):
    """What looks like a day may be something else ("PARC 03/10"): the model has the last word."""
    odd = record(printed_date="2026-03-05", lines="1")
    undated = record(printed_date="2026-03-07", lines="3", amount=46)
    rest = use(("set_lines_aside", {"lines": "2, 4-50", "reason": "not_an_entry"}))
    last = use(("set_lines_aside", {"lines": "51-60", "reason": "not_an_entry"}))
    await send(casa, ana, "", odd, odd, undated, rest, say("ok"), last, say("ok"), say("-"), file=STATEMENT)
    assert [day for day, _ in await happened(casa)] == ["2026-03-05", "2026-03-07"]


BILL = pdf([["Fatura de novembro", "05/09 Loja Casa Nova PARC 03/10 300,00"]])
THIRD = {"amount": 300, "counterparty": "Loja Casa Nova", "installments": 10, "installment": 3, "amount_is": "each"}


@pytest.mark.parametrize(("second", "expected"), [({"purchase_date": "2026-09-05"}, "2026-11-05"), ({}, "2026-09-05")])
async def test_the_day_a_bill_prints_beside_an_installment_may_be_that_of_the_purchase(casa, ana, second, expected):
    """September and the third of them make November, the month of the bill: the model is asked once, and decides."""
    call = THIRD | {"printed_date": "2026-09-05"}
    await send(casa, ana, "registra as compras da fatura", record(**call), record(**call | second), say("-"), file=BILL)
    assert "purchase_date" in casa.llm.tool_results(1)[-1]["error"]
    assert [day for day, _ in await happened(casa)] == [expected]


async def test_an_installment_with_a_day_of_its_own_month_is_recorded_at_once(casa, ana):
    await send(casa, ana, "registra as compras da fatura", record(**THIRD, printed_date="2026-11-05"), say("-"), file=BILL)
    assert [day for day, _ in await happened(casa)] == ["2026-11-05"]
