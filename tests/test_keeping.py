"""Pictures and documents are kept for 6 months of the casa's calendar, and lançamentos and messages for ever."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from nheww.llm import OutOfCredits
from tests.helpers import FakeLLM, say, use
from tests.over_http import ana  # noqa: F401 - fixtures
from tests.pdfs import pdf, scanned
from tests.phones import PASSWORD, Casa, log_in, write
from tests.pictures import drawn, receipt
from tests.test_files import casa, entry, exclude, item, on_disk, recorded, send, upload  # noqa: F401

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name


def noon(day: str) -> datetime:
    """In São Paulo, where the casa is."""
    return datetime.fromisoformat(f"{day}T15:00+00:00")


async def go_to(casa: Casa, phone, moment: datetime, *, ticks: bool = True) -> None:
    """The clock is there now, and nheww did what was due. The phone, asleep for months, logs in again."""
    casa.now = moment
    if ticks:
        await casa.tick()
    assert (await log_in(phone)).status_code == 200


async def sent_on(casa: Casa, phone, day: str, *files: bytes, key: str = "1", **more) -> dict:
    await go_to(casa, phone, noon(day), ticks=False)
    casa.llm.queue(say("ok"))
    message = (await send(phone, *(files or (receipt(),)), key=key, **more)).json()
    await casa.engine.idle()
    return message


async def opens(phone, message: dict) -> int:
    return (await phone.get(f"/api/files/{message['files'][0]['id']}")).status_code


# --- the last day ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sent", "last"),
    [
        ("2027-08-31", "2028-02-29"),
        ("2026-12-31", "2027-06-30"),
        ("2027-08-28", "2028-02-28"),
        ("2028-08-31", "2029-02-28"),
        ("2029-02-28", "2029-08-28"),
        ("2027-01-15", "2027-07-15"),
        ("2027-03-31", "2027-09-30"),
    ],
)
async def test_a_file_can_be_opened_until_the_last_day_of_its_six_months(casa, ana, sent, last):
    message = await sent_on(casa, ana, sent)
    [file] = message["files"]
    assert (file["until"], file["kept"], file["expired"]) == (last, True, False)
    end = datetime.fromisoformat(f"{last}T00:00-03:00") + timedelta(days=1)
    await go_to(casa, ana, end - timedelta(seconds=1))
    assert await opens(ana, message) == 200 and len(on_disk(casa)) == 2
    await go_to(casa, ana, end)
    assert await opens(ana, message) == 404 and on_disk(casa) == []  # the small one too
    [file] = (await item(ana, message["id"]))["files"]
    assert (file["until"], file["kept"], file["expired"], file["erased"]) == (None, False, True, False)


async def test_the_day_it_was_sent_is_the_one_of_the_casa(tmp_path):
    """23:30 of 31 August in Manaus is 1 September in UTC."""
    casa = Casa(tmp_path / "nheww.db")
    casa.timezone, casa.llm = "America/Manaus", FakeLLM()
    await casa.start()
    try:
        await casa.identity.set_login("Ana", PASSWORD)
        casa.now = datetime(2027, 9, 1, 3, 30, tzinfo=UTC)
        phone = await casa.logged_in()
        casa.llm.queue(say("ok"))
        message = (await send(phone, receipt())).json()
        await casa.engine.idle()
        assert message["files"][0]["until"] == "2028-02-29"
        await go_to(casa, phone, datetime(2028, 3, 1, 3, 59, tzinfo=UTC))
        assert await opens(phone, message) == 200
        await go_to(casa, phone, datetime(2028, 3, 1, 4, 0, tzinfo=UTC))
        assert await opens(phone, message) == 404
    finally:
        await casa.stop()


async def test_the_scheduler_wakes_at_the_midnight_after_the_last_day(casa, ana):
    await sent_on(casa, ana, "2026-12-31")
    casa.now = noon("2027-06-30")
    assert await casa.files.tidy(casa.now) == datetime.fromisoformat("2027-07-01T00:00-03:00")


# --- what stays, and what is told -----------------------------------------------------------------


async def test_the_message_and_the_lancamento_stay_and_a_device_that_was_away_learns_of_it(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    message = await recorded(casa, ana, receipt(), pdf([["TOTAL 70,50"]]), text="almoço", name="nota.pdf")
    before, last = await entry(ana), await casa.store.conversa_end()
    await go_to(casa, ana, noon("2027-07-01"))
    news = {one["id"]: one for one in await casa.store.conversa(last)}
    now = await item(ana, message["id"])
    assert now["text"] == "almoço" and [file["expired"] for file in now["files"]] == [True, True]
    assert now["files"][1]["name"] == "nota.pdf"
    line = next(one for one in (await ana.get("/api/conversa")).json()["items"] if one["entry"])
    assert {message["id"], line["id"]} <= news.keys()
    after = await entry(ana)
    assert after["receipt"]["expired"] and not after["receipt"]["erased"]
    assert {**after, "receipt": None} == {**before, "receipt": None}


async def test_a_document_of_another_format_has_its_months_too(casa, ana):
    message = await sent_on(casa, ana, "2026-12-31", b"<loja>Zebra Azul</loja>\n<valor>87,13</valor>\n", name="nota.xml")
    [file] = message["files"]
    assert (file["kind"], file["until"]) == ("document", "2027-06-30") and len(on_disk(casa)) == 1
    await go_to(casa, ana, noon("2027-07-01"))
    [file] = (await item(ana, message["id"]))["files"]
    assert file["expired"] and file["name"] == "nota.xml" and on_disk(casa) == []
    found = (await ana.post("/api/conversa/search", json={"words": "zebra"})).json()["results"]
    assert [(one["kind"], one["gone"]) for one in found] == [("file", "expired")]


async def test_a_lancamento_is_corrected_excluded_and_restored_without_its_file(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    await recorded(casa, ana, receipt())
    await go_to(casa, ana, noon("2027-07-01"))
    await exclude(ana)
    assert (await entry(ana))["excluded"]
    assert (await ana.post("/api/entries/1/restore")).status_code == 200
    back = await entry(ana)
    assert not back["excluded"] and back["receipt"]["expired"]
    await casa.store.update_transaction(1, {"amount": Decimal(71)})
    assert (await entry(ana))["amount"] == "71,00"
    await exclude(ana)
    await go_to(casa, ana, casa.now + timedelta(days=32))
    assert (await ana.get("/api/entries/1")).status_code == 404
    [message] = [one for one in (await ana.get("/api/conversa")).json()["items"] if one["files"]]
    # What happened to the file itself is that its months were over.
    assert (message["files"][0]["expired"], message["files"][0]["erased"]) == (True, False)
    await go_to(casa, ana, casa.now + timedelta(days=400))


async def test_a_receipt_erased_with_its_lancamento_is_not_said_to_have_had_its_months(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    message = await recorded(casa, ana, receipt())
    await exclude(ana)
    await go_to(casa, ana, casa.now + timedelta(days=32))
    await go_to(casa, ana, casa.now + timedelta(days=300))
    [file] = (await item(ana, message["id"]))["files"]
    assert (file["erased"], file["expired"], file["until"]) == (True, False, None)


async def test_one_that_did_not_come_back_in_a_restore_is_not_said_to_have_had_its_months(casa, ana):
    message = await sent_on(casa, ana, "2026-12-31")
    await casa.store.forget_file((await casa.files.names())[0])  # what restore.py does
    await go_to(casa, ana, noon("2028-01-01"))
    [file] = (await item(ana, message["id"]))["files"]
    assert (file["kept"], file["erased"], file["expired"], file["until"]) == (False, False, False, None)


# --- sent again -----------------------------------------------------------------------------------


async def test_the_same_file_sent_again_counts_from_the_last_time(casa, ana):
    first = await sent_on(casa, ana, "2026-12-31")
    last = await casa.store.conversa_end()
    second = await sent_on(casa, ana, "2027-05-10", key="2")
    assert second["files"][0]["until"] == "2027-11-10"
    assert (await item(ana, first["id"]))["files"][0]["until"] == "2027-11-10"
    assert first["id"] in [one["id"] for one in await casa.store.conversa(last)]  # devices are told
    await go_to(casa, ana, noon("2027-11-10"))
    assert await opens(ana, first) == await opens(ana, second) == 200
    await go_to(casa, ana, noon("2027-11-11"))
    assert await opens(ana, first) == await opens(ana, second) == 404


async def test_the_last_message_with_a_file_is_deleted_and_the_day_of_the_other_counts(casa, ana):
    """Deleting must not take a file away that another message has had for a month."""
    first = await sent_on(casa, ana, "2027-04-10")
    second = await sent_on(casa, ana, "2027-05-10", key="2")
    assert (await ana.post("/api/conversa/delete", json={"place": second["id"]})).status_code == 200
    await casa.tick()
    [file] = (await item(ana, first["id"]))["files"]
    assert (file["kept"], file["until"]) == (True, "2027-10-10")
    await go_to(casa, ana, noon("2027-10-11"))
    assert await opens(ana, first) == 404


async def test_one_sent_again_after_it_was_erased_is_recognised_and_opens(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    first = await recorded(casa, ana, receipt())
    await go_to(casa, ana, noon("2027-07-01"))
    second = await sent_on(casa, ana, "2027-07-02", key="2")
    assert "already sent before. Entries already made from it: #1" in casa.llm.last_context
    assert second["files"][0]["until"] == "2028-01-02"
    assert await opens(ana, second) == await opens(ana, first) == 200
    [file] = (await item(ana, first["id"]))["files"]
    assert file["kept"] and not file["expired"]


async def test_one_that_is_arriving_again_as_its_months_end_is_there_for_its_message(casa, ana):
    first = await sent_on(casa, ana, "2026-12-31")
    await go_to(casa, ana, datetime.fromisoformat("2027-06-30T23:59-03:00"))
    file = (await upload(ana, receipt())).json()["file"]
    casa.now += timedelta(minutes=2)
    await casa.tick()  # between the file and its message
    assert await opens(ana, first) == 404  # its own months are over
    casa.llm.queue(say("ok"))
    sent = await ana.post("/api/conversa", json={"key": "message-2", "text": "", "files": [{"file": file}]})
    await casa.engine.idle()
    assert sent.status_code == 201
    await go_to(casa, ana, casa.now + timedelta(days=3))
    assert await opens(ana, sent.json()) == 200


async def test_one_uploaded_again_and_never_sent_goes_a_day_later(casa, ana):
    first = await sent_on(casa, ana, "2026-12-31")
    await go_to(casa, ana, noon("2027-07-05"))
    await upload(ana, receipt())
    assert await opens(ana, first) == 404
    casa.pass_time(days=2)
    await casa.files.tidy()  # as on the next day that something arrives
    assert on_disk(casa) == []


# --- what is never erased -------------------------------------------------------------------------


async def test_a_file_nheww_has_not_read_yet_waits_until_it_is_read(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    casa.llm.perception_error = OutOfCredits("nothing left")
    message = (await send(ana, receipt())).json()
    await casa.engine.idle()
    await go_to(casa, ana, noon("2027-08-01"), ticks=False)
    await casa.restart()
    await casa.tick()
    assert await opens(ana, message) == 200
    assert (await item(ana, message["id"]))["files"][0]["until"] is None  # a day that is over is not said
    casa.llm.perception_error = None
    casa.llm.queue(say("ok"))
    await go_to(casa, ana, casa.now + timedelta(hours=1))
    await casa.engine.idle()
    assert casa.llm.images  # it read the picture itself
    await go_to(casa, ana, casa.now + timedelta(hours=1))
    assert await opens(ana, message) == 404


async def test_a_scanned_pdf_that_was_read_in_part_is_not_erased_before_the_rest(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    casa.llm.pages = ["Recibo um", OutOfCredits("nothing left")]
    message = (await send(ana, scanned(drawn(400, 500), drawn(500, 400)))).json()
    await casa.engine.idle()
    number = message["files"][0]["id"]
    assert await casa.store.pages_read(number) == {1: "Recibo um"}
    casa.llm.perception_error = OutOfCredits("still nothing")
    await go_to(casa, ana, noon("2027-08-01"), ticks=False)
    await casa.restart()
    await casa.tick()
    assert await opens(ana, message) == 200 and await casa.store.pages_read(number) == {1: "Recibo um"}
    casa.llm.perception_error, casa.llm.pages = None, ["Recibo dois"]
    casa.llm.queue(say("ok"))
    await go_to(casa, ana, casa.now + timedelta(hours=1))
    await casa.engine.idle()
    assert "Recibo um" in casa.llm.last_context and "Recibo dois" in casa.llm.last_context
    await go_to(casa, ana, casa.now + timedelta(hours=1))
    assert await opens(ana, message) == 404


async def test_a_clock_that_was_behind_when_a_file_arrived_does_not_make_it_old(casa, ana):
    """The server started with the clock of years ago, and it was put right later."""
    casa.now = noon("2027-05-10")
    await sent_on(casa, ana, "2027-05-10", receipt(width=700))
    casa.now = noon("2026-01-01")
    casa.llm.queue(say("ok"))
    message = (await send(ana, receipt(), key="2")).json()
    await casa.engine.idle()
    await casa.tick()
    await go_to(casa, ana, noon("2027-05-11"))
    assert await opens(ana, message) == 200
    assert (await item(ana, message["id"]))["files"][0]["until"] == "2027-11-10"


async def test_a_file_without_a_day_is_never_due(casa, ana):
    message = await sent_on(casa, ana, "2026-12-31")
    casa.db.run("UPDATE attachments SET sent_at = NULL")
    await go_to(casa, ana, noon("2036-12-31"))
    assert await opens(ana, message) == 200
    assert (await item(ana, message["id"]))["files"][0]["until"] is None


# --- days off, and stops in the middle ------------------------------------------------------------


async def test_what_came_due_while_nheww_was_off_goes_as_it_starts(casa, ana):
    message = await sent_on(casa, ana, "2026-12-31")
    await go_to(casa, ana, noon("2027-09-20"), ticks=False)
    await casa.restart()
    assert on_disk(casa) == [] and await opens(ana, message) == 404


@pytest.mark.parametrize("fails", ["small", "large", "row"])
async def test_a_stop_in_the_middle_is_finished_by_the_next_time(casa, ana, monkeypatch, fails):
    from pathlib import Path

    message = await sent_on(casa, ana, "2026-12-31")
    await go_to(casa, ana, noon("2027-07-01"), ticks=False)
    unlink, forget = Path.unlink, casa.store.forget_file

    def stops(path, **more):
        if ("small" in path.name) == (fails == "small") and fails != "row":
            raise OSError("stopped")
        unlink(path, **more)

    async def not_forgotten(file):
        if fails == "row":
            raise OSError("stopped")
        await forget(file)

    with monkeypatch.context() as broken:
        broken.setattr(Path, "unlink", stops)
        broken.setattr(casa.store, "forget_file", not_forgotten)
        with pytest.raises(OSError):
            await casa.files.tidy(casa.now)
    # Whatever is left, nobody is told that it can be opened.
    [file] = (await item(ana, message["id"]))["files"]
    assert file["expired"] and not file["kept"] and await opens(ana, message) == 404
    await casa.restart()
    assert on_disk(casa) == [] and await casa.files.names() == []


# --- what has no limit ----------------------------------------------------------------------------


async def test_ten_years_later_every_lancamento_and_message_is_there_and_the_totals_are_the_same(casa, ana):
    casa.now = noon("2026-12-10")
    await recorded(casa, ana, receipt(), text="almoço de hoje")
    await sent_on(casa, ana, "2026-12-11", receipt(width=700), key="2", text="olha a foto")

    async def all_of_it() -> tuple:
        items = (await ana.get("/api/conversa")).json()["items"]
        kept = [(one["id"], one["text"], one["entry"] and one["entry"]["amount"], len(one["files"])) for one in items]
        figures = (await ana.get("/api/painel", params={"period": "2026-12"})).json()
        return kept, figures["spending"], figures["income"], await casa.db_counts()

    async def counts() -> tuple:
        return tuple(casa.db.value(f"SELECT count(*) FROM {table}") for table in ("messages", "transactions", "attachments", "entry_changes"))

    casa.db_counts = counts
    before = await all_of_it()
    assert before[1] == "70,50"
    for _ in range(20):  # nheww looks after each half year, and not only once
        casa.pass_time(days=183)
        await casa.tick()
    await casa.restart()
    assert casa.now.date() > date(2036, 12, 10)
    ana = await casa.logged_in()
    assert await all_of_it() == before
    assert on_disk(casa) == []


# --- what nheww says of it, and what the search finds ----------------------------------------------


async def test_nheww_asked_for_a_file_that_was_erased_is_told_so_and_shows_nothing(casa, ana):
    await go_to(casa, ana, noon("2026-12-31"))
    await recorded(casa, ana, receipt())
    await go_to(casa, ana, noon("2027-07-01"))
    casa.llm.queue(use(("send_receipt", {"transaction_id": 1})), say("Esse comprovante já foi apagado: guardo cada um por 6 meses."))
    await write(ana, "nheww, me manda o comprovante do #1", "2")
    await casa.engine.idle()
    [refused] = casa.llm.tool_results()
    assert not refused["ok"] and "files are kept for 6 months, and this one was erased after that" in refused["error"]
    items = (await ana.get("/api/conversa")).json()["items"]
    assert items[-1]["text"].startswith("Esse comprovante já foi apagado") and not items[-1]["files"]


async def test_nheww_knows_that_only_the_text_is_left_of_a_file_somebody_replies_to(casa, ana):
    message = await sent_on(casa, ana, "2026-12-31")
    await go_to(casa, ana, noon("2027-07-01"))
    casa.llm.queue(say("Já foi apagada."))
    await ana.post("/api/conversa", json={"key": "message-2", "text": "nheww, me manda essa foto", "reply_to": message["id"]})
    await casa.engine.idle()
    assert "(only this text is left: the file was erased after 6 months)" in casa.llm.last_context


async def test_the_search_finds_what_was_read_in_an_erased_file_and_says_that_it_is_gone(casa, ana):
    async def found(words: str) -> list[tuple]:
        answer = await ana.post("/api/conversa/search", json={"words": words})
        return [(one["kind"], one["gone"], "".join(span["text"] for span in one["text"])) for one in answer.json()["results"]]

    await go_to(casa, ana, noon("2026-12-30"))
    casa.llm.reading = "PAID TO: Zebra Azul\nOTHER DETAILS: mesa 14"
    await recorded(casa, ana, receipt())
    casa.llm.reading = "PAID TO: Padaria Aurora"
    await sent_on(casa, ana, "2026-12-31", receipt(width=700), key="2")
    assert await found("aurora") == [("file", None, "Padaria Aurora")]
    assert await found("almoço zebra") == [("entry", None, "Zebra Azul")]
    await go_to(casa, ana, noon("2027-07-01"))
    assert await found("aurora") == [("file", "expired", "Padaria Aurora")]
    assert await found("almoço zebra") == [("entry", "expired", "Zebra Azul")]
    assert await found("sabor mineiro") == [("entry", None, "Almoço, Restaurantes")]  # not from the file
    await casa.restart()  # and all of it is read again
    assert await found("aurora") == [("file", "expired", "Padaria Aurora")]


async def test_nheww_does_not_promise_a_file_that_did_not_come_back_in_a_restore(casa, ana):
    await recorded(casa, ana, receipt())
    await casa.store.forget_file((await casa.files.names())[0])  # what restore.py does
    casa.llm.queue(use(("send_receipt", {"transaction_id": 1})), say("Não tenho mais esse comprovante."))
    await write(ana, "nheww, me manda o comprovante do #1", "2")
    await casa.engine.idle()
    [refused] = casa.llm.tool_results()
    assert not refused["ok"] and "did not come back" in refused["error"] and "6 months" not in refused["error"]
