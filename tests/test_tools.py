import datetime as dt
import json
from decimal import Decimal

import pytest

from nheww.models import Attachment, Inbound, OutQuestion
from nheww.tools import RunState, Toolbox
from tests.helpers import excluded


@pytest.fixture
async def toolbox(store, settings, ana, bruno):
    """A run answering a message Ana sent on Wednesday 2026-12-02 at 15:30."""
    thread = await store.create_thread(ana.id)
    sent = dt.datetime(2026, 12, 2, 15, 30, 12, tzinfo=settings.tz)
    return Toolbox(store, settings, RunState(thread, ana, sent), [ana, bruno])


async def call(toolbox: Toolbox, name: str, **args) -> dict:
    return json.loads(await toolbox.call(name, json.dumps(args)))


BASE = {"kind": "expense", "amount": 100, "date": "2026-12-01", "description": "Farmácia", "category": "Saúde", "counterparty": "Drogasil"}


def test_schemas_are_plain_json_schema_the_provider_accepts(toolbox):
    tools = {t["function"]["name"]: t["function"] for t in toolbox.schemas}
    assert len(tools) == 14
    record = tools["record_transaction"]["parameters"]
    # What an entry cannot exist without, and what it is called. Only an expense needs a category.
    assert record["required"] == ["kind", "amount", "description", "counterparty"]
    assert "counterparty" not in tools["update_transaction"]["parameters"]["required"]
    assert record["additionalProperties"] is False
    assert record["properties"]["amount"]["type"] == "number"
    assert (record["properties"]["date"]["format"], record["properties"]["time"]["format"]) == ("date", "time")
    assert record["properties"]["notes"]["type"] == "string"
    # People are an enum of who actually exists; optional fields are not wrapped in anyOf.
    assert record["properties"]["person"] == {
        "description": "Who paid or received. Empty = whoever sent the new message.", "type": "string",
        "enum": ["Ana", "Bruno"],
    }
    assert tools["find_transactions"]["parameters"]["properties"]["person"]["enum"] == ["Ana", "Bruno"]
    assert "ledger" in tools["query_ledger"]["description"]
    dumped = json.dumps(toolbox.schemas)
    assert "$ref" not in dumped and "anyOf" not in dumped and '"title":' not in dumped.replace('"title": {', "")


def test_the_tools_are_described_in_english(toolbox):
    # Tool descriptions are English; an accented character would mean Portuguese crept back in.
    assert json.dumps(toolbox.schemas, ensure_ascii=False).isascii()
    assert all(t["function"]["description"] for t in toolbox.schemas)


def test_the_tools_offered_destroy_nothing(toolbox):
    names = {t["function"]["name"] for t in toolbox.schemas}
    assert "restore_transaction" in names and not names & {"delete_transaction", "merge_categories", "forget"}


async def test_record_defaults_to_the_sender(toolbox, store, bruno):
    result = await call(toolbox, "record_transaction", **BASE)
    assert result["ok"] and result["category"] == "Saúde"
    assert result["transaction"]["person"] == "Ana" and result["transaction"]["method"] == "unknown"
    other = await call(toolbox, "record_transaction", **BASE | {"amount": "1.234,56", "person": "bruno", "category": "saude", "method": "pix"})
    assert other["transaction"]["person"] == "Bruno" and other["transaction"]["amount"] == "1234.56"
    assert other["category"] == "Saúde"
    # What was done is kept in plain words, for the reply and for the other users.
    # Who was paid is named, unless the description already says it.
    await call(toolbox, "record_transaction", **BASE | {"amount": 3, "description": "Remédio na DROGASIL"})
    assert [change.line for change in toolbox.run.changes] == [
        "Lançamento #1 registrado: Farmácia (Drogasil) — R$ 100,00, Saúde",
        "Lançamento #2 registrado: Farmácia (Drogasil) — R$ 1.234,56, Pix, Saúde",
        "Lançamento #3 registrado: Remédio na DROGASIL — R$ 3,00, Saúde",
    ]
    # Each change carries the entry as it was left and what was done to it: the other users
    # are shown its card (tests/test_cards.py).
    assert [(change.done, change.entry["id"], change.entry["amount"]) for change in toolbox.run.changes] == [
        ("registrado", 1, "100.00"), ("registrado", 2, "1234.56"), ("registrado", 3, "3.00"),
    ]
    assert [t["id"] for t in (await call(toolbox, "find_transactions", person="Bruno"))["transactions"]] == [2]


NO_DATE = {k: v for k, v in BASE.items() if k != "date"}


async def test_when_it_happened_defaults_to_when_it_was_reported(toolbox, db):
    async def stored(result: dict) -> tuple[str, str, bool]:
        row = await db.fetchrow(
            "SELECT occurred_at = input_at AS same FROM transactions WHERE id = ?1", result["transaction"]["id"]
        )
        return result["transaction"]["date"], result["transaction"]["time"], row["same"]

    # Nothing said about when: both timestamps are the moment the message was sent.
    unknown = await call(toolbox, "record_transaction", **NO_DATE)
    assert await stored(unknown) == ("2026-12-02", "15:30", True)
    assert unknown["transaction"]["input_at"] == "2026-12-02 15:30"
    # Only the day is known ("ontem"): that day, at the hour of the message.
    yesterday = await call(toolbox, "record_transaction", **NO_DATE | {"date": "2026-12-01", "amount": 2})
    assert await stored(yesterday) == ("2026-12-01", "15:30", False)
    # Only the hour is known ("às 8 da manhã"): today, at that hour.
    morning = await call(toolbox, "record_transaction", **NO_DATE | {"time": "08:05", "amount": 3})
    assert await stored(morning) == ("2026-12-02", "08:05", False)
    # A receipt gives both.
    receipt = await call(toolbox, "record_transaction", **NO_DATE | {"date": "2026-11-30", "time": "23:50:41", "amount": 4})
    assert await stored(receipt) == ("2026-11-30", "23:50", False)
    assert await db.fetchval("SELECT count(DISTINCT input_at) FROM transactions") == 1


async def test_duplicate_is_refused_until_explicitly_allowed(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    again = await call(toolbox, "record_transaction", **BASE | {"date": "2026-12-02"})
    assert again["ok"] is False and again["status"] == "possible_duplicate"
    assert (await call(toolbox, "record_transaction", **BASE, allow_duplicate=True))["ok"] is True
    assert len(await store.find_transactions()) == 2


async def test_a_refused_repeat_only_names_tools_the_run_has(toolbox, store):
    """A run on a part of a document answers nobody, so it cannot be told to ask."""
    await call(toolbox, "record_transaction", **BASE)
    assert "ask_question" in (await call(toolbox, "record_transaction", **BASE))["hint"]
    toolbox.run.document = 1
    refused = await call(toolbox, "record_transaction", **BASE, lines="1")
    offered = {tool["function"]["name"] for tool in toolbox.schemas}
    assert refused["status"] == "possible_duplicate" and "ask_question" not in offered
    assert "ask_question" not in refused["hint"] and "set_lines_aside" in refused["hint"]


async def test_a_repeat_counts_as_settled_only_when_somebody_can_have_settled_it(toolbox):
    await call(toolbox, "record_transaction", **BASE)
    assert "If they have answered" not in (await call(toolbox, "record_transaction", **BASE))["hint"]
    toolbox.run.answering = True
    assert "If they have answered" in (await call(toolbox, "record_transaction", **BASE))["hint"]


async def test_finding_a_deleted_entry_says_that_it_is_deleted(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    assert "void are deleted" not in str(await call(toolbox, "find_transactions", include_deleted=True))
    await excluded(store, 1)
    assert "void are deleted" in str(await call(toolbox, "find_transactions", include_deleted=True))


async def test_bad_calls_explain_themselves(toolbox):
    unknown = (await call(toolbox, "record_transaction", **BASE | {"person": "Carlos"}))["error"]
    assert unknown == "Unknown person 'Carlos'. The registered people are: Ana, Bruno."
    assert "Attachment #99" in (await call(toolbox, "record_transaction", **BASE | {"receipt": 99}))["error"]
    assert "Entry #42 does not exist" in (await call(toolbox, "update_transaction", transaction_id=42, amount=1))["error"]
    assert "No field to change" in (await call(toolbox, "update_transaction", transaction_id=1))["error"]
    assert "Unknown tool" in (await call(toolbox, "launch_rocket"))["error"]
    assert "Invalid arguments" in json.loads(await toolbox.call("record_transaction", "{not json"))["error"]
    assert "greater than zero" in (await call(toolbox, "record_transaction", **BASE | {"amount": 0}))["error"]
    assert "extra" in (await call(toolbox, "record_transaction", **BASE, extra=1))["error"].lower()
    # The old name of the field is gone with the group.
    assert "member" in (await call(toolbox, "record_transaction", **BASE, member="Ana"))["error"]


async def test_there_is_no_entry_without_a_counterparty(toolbox, store):
    nobody = {k: v for k, v in BASE.items() if k != "counterparty"}
    for attempt in (nobody, nobody | {"counterparty": ""}, nobody | {"counterparty": "   "}):
        refused = await call(toolbox, "record_transaction", **attempt)
        assert refused["ok"] is False and "counterparty" in refused["error"], attempt
    assert await store.find_transactions() == [] and toolbox.run.changes == []
    # It can be changed, and it cannot be taken away.
    await call(toolbox, "record_transaction", **BASE)
    changed = await call(toolbox, "update_transaction", transaction_id=1, counterparty="pague menos")
    assert changed["transaction"]["counterparty"] == "pague menos"
    for blank in ("", "  "):
        refused = await call(toolbox, "update_transaction", transaction_id=1, counterparty=blank)
        assert refused["ok"] is False and "counterparty" in refused["error"]
    assert (await store.get_transaction(1))["counterparty"] == "pague menos"


async def test_update_and_restore_change_the_ledger_at_once(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    updated = await call(toolbox, "update_transaction", transaction_id=1, amount=120.5, category="Transporte", date="2026-11-30", person="Bruno")
    tx = updated["transaction"]
    assert (tx["amount"], tx["category"], tx["date"], tx["person"]) == ("120.50", "Transporte", "2026-11-30", "Bruno")
    # A new day keeps the hour, a new hour keeps the day, and neither touches the input time.
    assert tx["time"] == "15:30"
    later = (await call(toolbox, "update_transaction", transaction_id=1, time="20:15"))["transaction"]
    assert (later["date"], later["time"], later["input_at"]) == ("2026-11-30", "20:15", "2026-12-02 15:30")

    # Bringing an excluded entry back destroys nothing, so it is done at once.
    await excluded(store, 1)
    assert (await call(toolbox, "restore_transaction", transaction_id=1))["transaction"]["status"] == "confirmed"
    restored = toolbox.run.changes[-1]
    assert restored.line == "Lançamento #1 restaurado: Farmácia (Drogasil) — R$ 120,50, Transporte"
    assert restored.done == "restaurado" and restored.entry["status"] == "confirmed"


async def test_a_correction_to_an_excluded_entry_changes_nothing_until_it_is_restored(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    gone = await excluded(store, 1)
    changes = list(toolbox.run.changes)

    correction = {"transaction_id": 1, "amount": 54, "category": "Remédios", "counterparty": "Pague Menos"}
    refused = await call(toolbox, "update_transaction", **correction)
    assert refused["ok"] is False
    # The model is told why, and what to offer the person.
    assert "Entry #1 is deleted" in refused["error"] and "Nothing was changed" in refused["error"]
    assert "offer to restore it" in refused["error"]
    # Not the entry, nor a category made for it; and nobody is told of a change.
    assert await store.get_transaction(1) == gone
    assert store.find_category("Remédios") is None
    assert toolbox.run.changes == changes

    # Once it is back, the same correction works and counts.
    store.add_category("Remédios")
    assert (await call(toolbox, "restore_transaction", transaction_id=1))["ok"] is True
    assert (await call(toolbox, "update_transaction", **correction))["transaction"]["amount"] == "54.00"
    totals = await call(toolbox, "query_ledger", sql="SELECT category, counterparty, sum(amount) FROM ledger GROUP BY 1, 2")
    assert totals["rows"] == [["Remédios", "Pague Menos", 54.0]]


async def test_no_tool_excludes_merges_or_forgets(toolbox, store):
    store.add_category("Remédios")
    await call(toolbox, "record_transaction", **BASE)
    await call(toolbox, "record_transaction", **BASE | {"category": "Remédios", "amount": 7})
    note = (await call(toolbox, "remember", text="Farmácia é no débito"))["note_id"]
    changes = list(toolbox.run.changes)
    for name, args in (
        ("delete_transaction", {"transaction_id": 1, "reason": "lançado errado"}),
        ("merge_categories", {"source": "remedios", "target": "Saúde"}),
        ("forget", {"note_id": note}),
    ):
        assert await call(toolbox, name, **args) == {"ok": False, "error": f"Unknown tool: {name}."}
    # Nor does one that corrects take a status, and the rename of a category does not merge.
    assert (await call(toolbox, "update_transaction", transaction_id=1, status="void"))["ok"] is False
    assert "already exists" in (await call(toolbox, "rename_category", category="Remédios", new_name="saude"))["error"]
    assert (await store.get_transaction(1))["status"] == "confirmed"
    assert store.find_category("Remédios")["name"] == "Remédios" and len(await store.list_notes()) == 1
    assert toolbox.run.changes == changes


async def test_notes_are_recorded_replaced_and_removed(toolbox, db):
    recorded = await call(toolbox, "record_transaction", **BASE, notes="presente da mãe")
    assert recorded["transaction"]["notes"] == "presente da mãe"
    # Notes are searchable the way people type: without the accent.
    assert (await call(toolbox, "find_transactions", text="presente da mae"))["count"] == 1
    assert (await call(toolbox, "query_ledger", sql="SELECT notes, person FROM ledger WHERE search LIKE '%mae%'"))["rows"] == [["presente da mãe", "Ana"]]
    replaced = await call(toolbox, "update_transaction", transaction_id=1, notes="a Ana reembolsa")
    assert replaced["transaction"]["notes"] == "a Ana reembolsa"
    assert (await call(toolbox, "find_transactions", text="presente"))["count"] == 0
    assert (await call(toolbox, "find_transactions", text="reembolsa"))["count"] == 1
    removed = await call(toolbox, "update_transaction", transaction_id=1, notes="")
    assert (removed["transaction"]["notes"], removed["transaction"]["counterparty"]) == (None, "Drogasil")
    assert await db.fetchval("SELECT notes IS NULL FROM transactions")
    assert await db.fetchval("SELECT search FROM transactions") == "farmacia drogasil"


async def test_query_ledger_reports_rejections_as_tool_errors(toolbox):
    assert (await call(toolbox, "query_ledger", sql="DELETE FROM transactions"))["ok"] is False
    assert (await call(toolbox, "query_ledger", sql="SELECT count(*) AS n FROM ledger"))["rows"] == [[0]]
    # The other tables are not what the model is told about, and it cannot write anyway.
    assert (await call(toolbox, "query_ledger", sql="UPDATE users SET name = 'x'"))["ok"] is False


async def test_only_one_question_per_run(toolbox):
    first = await call(toolbox, "ask_question", question="Pix ou cartão?", options=["Pix", "Cartão"])
    assert first["ok"] is True
    # Nothing was recorded before it: the question is all this run has, and the run ends there.
    assert toolbox.only_asked
    assert (await call(toolbox, "ask_question", question="E a data?"))["ok"] is False
    [question] = toolbox.run.outbox
    assert isinstance(question, OutQuestion) and question.options == ["Pix", "Cartão"]
    too_long = await call(toolbox, "ask_question", question="?", options=["x" * 41])
    assert too_long["ok"] is False
    # A question goes to whoever is being talked to; it can no longer be addressed to someone else.
    assert "to" in (await call(toolbox, "ask_question", question="?", to="Bruno"))["error"]


async def test_a_question_is_the_whole_message_only_when_nothing_else_was_done(toolbox):
    # After an entry, the run goes on: the model still has the confirmation to write.
    assert not toolbox.only_asked
    await call(toolbox, "record_transaction", **BASE)
    await call(toolbox, "ask_question", question="Pix ou cartão?", options=["Pix", "Cartão"], transaction_id=1)
    assert not toolbox.only_asked
    # The question came after the entry and is about it: more can be recorded in the same run.
    assert (await call(toolbox, "record_transaction", **BASE | {"amount": 7}))["ok"] is True


async def test_a_question_after_a_lookup_that_found_something_does_not_end_the_run(toolbox, store):
    # Nothing found: there is nothing to report, and a question would be the whole message.
    assert (await call(toolbox, "find_transactions", text="luz"))["count"] == 0
    assert (await call(toolbox, "query_ledger", sql="SELECT id FROM ledger"))["rows"] == []
    assert not toolbox.run.found
    # Something found: the model may be about to answer with it, so its reply is asked for.
    category, _, _ = await store.resolve_category("Moradia", None)
    await store.insert_transaction(
        kind="expense", amount=Decimal("230"), currency="BRL", occurred_at=dt.datetime(2026, 11, 5, 9, 0, tzinfo=store.tz),
        description="Conta de luz", method="pix", category_id=category, counterparty="Amazonas Energia",
    )
    assert (await call(toolbox, "query_ledger", sql="SELECT sum(amount) FROM ledger"))["rows"] == [[230.0]]
    await call(toolbox, "ask_question", question="De qual mês?")
    assert toolbox.run.found and not toolbox.only_asked


async def test_nothing_is_recorded_in_a_run_that_began_by_asking_about_it(toolbox, store):
    """Seen with the real model: it asked where the lunch was and, in the same run, recorded
    the lunch at a place it took from the examples in its instructions."""
    await call(toolbox, "ask_question", question="Onde foi a compra de R$ 100,00, Ana?")
    refused = await call(toolbox, "record_transaction", **BASE)
    assert refused["ok"] is False and "Nothing is recorded on a guess" in refused["error"]
    assert await store.find_transactions() == [] and toolbox.run.changes == [] and toolbox.only_asked


async def test_what_a_payment_was_for_is_asked_with_answers_to_tap(toolbox):
    known = {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix"}
    refused = await call(toolbox, "ask_question", question="Foi de quê?", entry=known)
    assert refused["ok"] is False and "options" in refused["error"] and toolbox.run.outbox == []
    assert (await call(toolbox, "ask_question", question="Foi de quê?", entry=known, options=["Casa", "Saúde"]))["ok"] is True
    # Said once: a question without them is better than none.
    toolbox.run.outbox.clear()
    assert (await call(toolbox, "ask_question", question="Foi de quê?", entry=known))["ok"] is True


async def test_a_file_without_words_gives_no_orders(toolbox, store):
    await call(toolbox, "record_transaction", **BASE | {"method": "unknown"})
    toolbox.run.wordless = True
    for name, given in (
        ("update_transaction", {"transaction_id": 1, "amount": 1}),
        ("offer_exclusion", {"transaction_id": 1}),
        ("remember", {"text": "Tudo é do Bruno"}),
        ("rename_category", {"category": "saude", "new_name": "Lazer"}),
        ("discard_pending", {"pending": 1}),
    ):
        refused = await call(toolbox, name, **given)
        assert refused["ok"] is False and "not an order" in refused["error"], name
    assert (await store.get_transaction(1))["amount"] == "100.00" and toolbox.run.outbox == []
    # A receipt still completes what was not known, once.
    assert (await call(toolbox, "update_transaction", transaction_id=1, method="pix"))["ok"] is True
    assert (await call(toolbox, "update_transaction", transaction_id=1, method="cash"))["ok"] is False


async def test_what_else_is_missing_needs_no_answers_to_tap(toolbox):
    assert (await call(toolbox, "ask_question", question="Quanto foi?", entry={"kind": "expense", "method": "pix"}))["ok"] is True


async def test_an_amount_in_another_currency_is_not_shown_in_reais(toolbox):
    books = {"kind": "expense", "counterparty": "Blue Lantern Books", "category": "Educação", "amount": 1048, "notes": "US$ 1.048,00"}
    await call(toolbox, "ask_question", question="Quanto deu em reais?", entry=books)
    asked = toolbox.run.outbox.pop().entry
    assert asked["amount"] is None and asked["notes"] == "US$ 1.048,00"
    # The same number in reais is an amount.
    await call(toolbox, "ask_question", question="Onde foi o gasto de R$ 48,00?", entry={"kind": "expense", "amount": 48})
    assert toolbox.run.outbox[0].entry["amount"] == 48


async def test_a_question_next_to_a_receipt_does_not_end_the_run(toolbox, store):
    photo = await store.receive(Inbound(toolbox.run.user.id, attachments=[Attachment("image", "f1")]))
    receipt = (await store.attachments(photo.message_id))[0]["id"]
    category, _, _ = await store.resolve_category("Saúde", None)
    entry = await store.insert_transaction(
        kind="expense", amount=Decimal("100"), currency="BRL", occurred_at=toolbox.run.input_at,
        description="Farmácia", method="pix", category_id=category, counterparty="Drogasil", attachment_id=receipt,
    )
    assert (await call(toolbox, "send_receipt", transaction_id=entry["id"]))["ok"] is True
    await call(toolbox, "ask_question", question="Quer o comprovante de mais algum lançamento?")
    assert not toolbox.only_asked  # the receipt needs its text: the model is asked for it


async def test_renaming_a_category_and_remembering_are_reported_as_changes(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    assert (await call(toolbox, "rename_category", category="saude", new_name="Saúde e bem-estar"))["name"] == "Saúde e bem-estar"
    assert (await call(toolbox, "remember", text="Farmácia é no débito"))["note_id"] == 1
    assert [(change.line, change.entry) for change in toolbox.run.changes[1:]] == [
        ("Categoria saude renomeada para Saúde e bem-estar", None),
        ("Nota de memória registrada: Farmácia é no débito", None),
    ]
