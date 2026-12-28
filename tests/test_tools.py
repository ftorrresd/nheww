import datetime as dt
import json
from decimal import Decimal

import pytest

from nheww.models import OutChart, OutQuestion
from nheww.prompts import SYSTEM_PROMPT, VISION_INSTRUCTIONS
from nheww.store import StoreError
from nheww.tools import DESTRUCTIVE, RunState, Toolbox, execute_destructive
from tests.helpers import KEY


@pytest.fixture
async def toolbox(store, settings, ana, bruno):
    """A run answering a message Ana sent on Wednesday 2026-12-02 at 15:30."""
    thread = await store.create_thread(ana.id, ana.chat_id)
    sent = dt.datetime(2026, 12, 2, 15, 30, 12, tzinfo=settings.tz)
    return Toolbox(store, settings, RunState(thread, ana, sent), [ana, bruno])


async def call(toolbox: Toolbox, name: str, **args) -> dict:
    return json.loads(await toolbox.call(name, json.dumps(args)))


BASE = {"kind": "expense", "amount": 100, "date": "2026-12-01", "description": "Farmácia", "category": "Saúde", "counterparty": "Drogasil"}


def test_schemas_are_plain_json_schema_the_provider_accepts(toolbox):
    tools = {t["function"]["name"]: t["function"] for t in toolbox.schemas}
    assert len(tools) == 13
    record = tools["record_transaction"]["parameters"]
    # The four things an entry cannot exist without, and what it is called.
    assert record["required"] == ["kind", "amount", "description", "counterparty", "category"]
    assert "ask the person first" in record["properties"]["counterparty"]["description"]
    assert "ask the person first" in record["properties"]["category"]["description"]
    assert "counterparty" not in tools["update_transaction"]["parameters"]["required"]
    assert record["additionalProperties"] is False
    assert record["properties"]["amount"]["type"] == "number"
    assert (record["properties"]["date"]["format"], record["properties"]["time"]["format"]) == ("date", "time")
    assert record["properties"]["notes"]["type"] == "string"
    # People are an enum of who actually exists; optional fields are not wrapped in anyOf.
    assert record["properties"]["person"] == {
        "description": "Who paid or received. Empty = whoever sent the message.", "type": "string",
        "enum": ["Ana", "Bruno"],
    }
    assert tools["find_transactions"]["parameters"]["properties"]["person"]["enum"] == ["Ana", "Bruno"]
    assert set(tools["send_chart"]["parameters"]["properties"]) >= {"kind", "title", "labels", "series"}
    assert "ledger" in tools["query_ledger"]["description"]
    dumped = json.dumps(toolbox.schemas)
    assert "$ref" not in dumped and "anyOf" not in dumped and '"title":' not in dumped.replace('"title": {', "")


def test_the_model_is_instructed_in_english_and_answers_in_portuguese(toolbox):
    # Tool descriptions are English; an accented character would mean Portuguese crept back in.
    assert json.dumps(toolbox.schemas, ensure_ascii=False).isascii()
    assert all(t["function"]["description"] for t in toolbox.schemas)
    # The standing instructions are English and say which language people read.
    assert SYSTEM_PROMPT.startswith("You are nheww")
    assert "Everything they read is written in natural Brazilian Portuguese" in SYSTEM_PROMPT
    # The receipt reader is told to copy the receipt, not to translate it.
    assert "do not translate them" in VISION_INSTRUCTIONS


def test_the_model_is_told_what_it_cannot_do_and_never_holds_the_key(toolbox, settings):
    tools = {t["function"]["name"]: t["function"]["description"] for t in toolbox.schemas}
    for name in DESTRUCTIVE:
        assert "DESTRUCTIVE: calling this executes nothing" in tools[name]
    assert "restore_transaction" not in DESTRUCTIVE and "DESTRUCTIVE" not in tools["restore_transaction"]
    assert "You can only request them" in SYSTEM_PROMPT and "Never ask for the key" in SYSTEM_PROMPT
    # Nothing the model reads contains the key.
    assert settings.access_key == KEY
    assert KEY not in SYSTEM_PROMPT and KEY not in json.dumps(toolbox.schemas)


async def test_record_defaults_to_the_sender_and_creates_the_category(toolbox, store, bruno):
    result = await call(toolbox, "record_transaction", **BASE)
    assert result["ok"] and result["category_created"] is True
    assert result["transaction"]["person"] == "Ana" and result["transaction"]["method"] == "unknown"
    other = await call(toolbox, "record_transaction", **BASE | {"amount": "1.234,56", "person": "bruno", "category": "saude", "method": "pix"})
    assert other["transaction"]["person"] == "Bruno" and other["transaction"]["amount"] == "1234.56"
    assert other["category"] == "Saúde" and other["category_created"] is False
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
    updated = await call(toolbox, "update_transaction", transaction_id=1, amount=120.5, category="Farmácia", date="2026-11-30", person="Bruno")
    tx = updated["transaction"]
    assert (tx["amount"], tx["category"], tx["date"], tx["person"]) == ("120.50", "Farmácia", "2026-11-30", "Bruno")
    # A new day keeps the hour, a new hour keeps the day, and neither touches the input time.
    assert tx["time"] == "15:30"
    later = (await call(toolbox, "update_transaction", transaction_id=1, time="20:15"))["transaction"]
    assert (later["date"], later["time"], later["input_at"]) == ("2026-11-30", "20:15", "2026-12-02 15:30")

    # Bringing a deleted entry back destroys nothing, so it needs no authorization.
    await store.set_transaction_status(1, "void")
    assert (await call(toolbox, "restore_transaction", transaction_id=1))["transaction"]["status"] == "confirmed"
    restored = toolbox.run.changes[-1]
    assert restored.line == "Lançamento #1 restaurado: Farmácia (Drogasil) — R$ 120,50, Farmácia"
    assert restored.done == "restaurado" and restored.entry["status"] == "confirmed"
    assert not toolbox.halted and toolbox.run.pending == []


async def test_a_correction_to_an_excluded_entry_changes_nothing_until_it_is_restored(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    excluded = await store.set_transaction_status(1, "void")
    changes = list(toolbox.run.changes)

    correction = {"transaction_id": 1, "amount": 54, "category": "Remédios", "counterparty": "Pague Menos"}
    refused = await call(toolbox, "update_transaction", **correction)
    assert refused["ok"] is False
    # The model is told why, and what to offer the person.
    assert "Entry #1 is deleted" in refused["error"] and "Nothing was changed" in refused["error"]
    assert "offer to restore it" in refused["error"]
    # Not the entry, nor a category made for it; and nobody is told of a change.
    assert await store.get_transaction(1) == excluded
    assert [c["name"] for c in await store.list_categories()] == ["Saúde"]
    assert toolbox.run.changes == changes

    # Once it is back, the same correction works and counts.
    assert (await call(toolbox, "restore_transaction", transaction_id=1))["ok"] is True
    assert (await call(toolbox, "update_transaction", **correction))["transaction"]["amount"] == "54.00"
    totals = await call(toolbox, "query_ledger", sql="SELECT category, counterparty, sum(amount) FROM ledger GROUP BY 1, 2")
    assert totals["rows"] == [["Remédios", "Pague Menos", 54.0]]


async def test_destructive_tools_execute_nothing_and_park_the_request(toolbox, store, db):
    await call(toolbox, "record_transaction", **BASE)
    await call(toolbox, "record_transaction", **BASE | {"category": "Remédios", "amount": 7})
    note = (await call(toolbox, "remember", text="Farmácia é no débito"))["note_id"]
    changes = list(toolbox.run.changes)

    deleted = await call(toolbox, "delete_transaction", transaction_id=1, reason="lançado errado")
    assert (deleted["ok"], deleted["status"]) == (True, "authorization_required") and "NOT executed" in deleted["detail"]
    assert toolbox.halted  # the agent loop stops here: the model writes nothing about it
    merged = await call(toolbox, "merge_categories", source="remedios", target="Saúde")
    forgotten = await call(toolbox, "forget", note_id=note)
    assert merged["status"] == forgotten["status"] == "authorization_required"

    # Nothing changed: the entry, both categories and the note are all still there.
    assert (await store.get_transaction(1))["status"] == "confirmed"
    assert len(await store.list_categories()) == 2 and len(await store.list_notes()) == 1
    assert toolbox.run.changes == changes
    # What was asked is kept, checked and described in plain words for the person to authorize.
    assert toolbox.run.pending == [
        {
            "tool": "delete_transaction", "args": {"transaction_id": 1, "reason": "lançado errado"},
            "summary": "Excluir o lançamento #1: Farmácia (Drogasil) — R$ 100,00, Saúde, em 01/12/2026",
        },
        {
            "tool": "merge_categories", "args": {"source": "remedios", "target": "Saúde"},
            "summary": "Incorporar a categoria Remédios (1 lançamentos) à categoria Saúde; a categoria Remédios deixa de existir",
        },
        {"tool": "forget", "args": {"note_id": note}, "summary": "Apagar a nota de memória: Farmácia é no débito"},
    ]
    assert await db.fetchval("SELECT count(*) FROM audit_log WHERE result LIKE '%authorization_required%'") == 3

    # Only the program can carry them out, and it says what it did.
    done = [await execute_destructive(store, operation) for operation in toolbox.run.pending]
    assert [change.line for change in done] == [
        "Lançamento #1 excluído: Farmácia (Drogasil) — R$ 100,00, Saúde",
        "Categoria Remédios incorporada a Saúde (1 lançamentos)",
        "Nota de memória apagada: Farmácia é no débito",
    ]
    # The deleted entry goes with its change, for the card the other users are shown; what is
    # not an entry has none.
    assert done[0].done == "excluído" and done[0].entry["id"] == 1 and done[0].entry["counterparty"] == "Drogasil"
    assert [change.entry for change in done[1:]] == [None, None]
    assert (await store.get_transaction(1))["status"] == "void"
    assert [c["name"] for c in await store.list_categories()] == ["Saúde"] and await store.list_notes() == []
    # Carried out twice, the second time finds nothing left to destroy.
    for operation in toolbox.run.pending:
        with pytest.raises(StoreError):
            await execute_destructive(store, operation)
    with pytest.raises(StoreError, match="not a destructive operation"):
        await execute_destructive(store, {"tool": "record_transaction", "args": BASE})


async def test_a_destructive_request_for_something_that_is_not_there_is_refused(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    assert "Entry #42 does not exist" in (await call(toolbox, "delete_transaction", transaction_id=42, reason="x"))["error"]
    assert "Category 'Lazer' does not exist" in (await call(toolbox, "merge_categories", source="Lazer", target="Saúde"))["error"]
    assert "same category" in (await call(toolbox, "merge_categories", source="saude", target="Saúde"))["error"]
    assert "Note 9 does not exist" in (await call(toolbox, "forget", note_id=9))["error"]
    await store.set_transaction_status(1, "void")
    assert "already deleted" in (await call(toolbox, "delete_transaction", transaction_id=1, reason="x"))["error"]
    assert toolbox.run.pending == [] and not toolbox.halted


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
    # The tables behind the gate are not what the model is told about, and it cannot write anyway.
    assert (await call(toolbox, "query_ledger", sql="UPDATE users SET status = 'active'"))["ok"] is False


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
    asked = await call(toolbox, "ask_question", question="Pix ou cartão?", options=["Pix", "Cartão"], transaction_id=1)
    assert not toolbox.only_asked
    assert "the reply confirms what you recorded or changed" in asked["status"]
    assert "Record nothing about what you asked until the answer arrives" in asked["status"]
    # The model is told beforehand what a question on its own does.
    ask = next(t["function"] for t in toolbox.schemas if t["function"]["name"] == "ask_question")
    assert "calling it ends the turn at once and the question is the only message the person gets" in ask["description"]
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


async def test_a_question_next_to_a_chart_does_not_end_the_run(toolbox):
    await call(toolbox, "send_chart", kind="bar", title="Gastos", labels=["a"], series=[{"name": "Gastos", "values": [1]}])
    await call(toolbox, "ask_question", question="Quer o detalhe de alguma categoria?")
    assert not toolbox.only_asked  # the chart needs its text: the model is asked for it


async def test_chart_is_rendered_or_the_problem_is_explained(toolbox):
    ok = await call(toolbox, "send_chart", kind="line", title="Evolução", labels=["out", "nov"], series=[{"name": "Gastos", "values": [1, 2]}])
    assert ok["ok"] is True and isinstance(toolbox.run.outbox[0], OutChart)
    bad = await call(toolbox, "send_chart", kind="bar", title="x", labels=["a", "b"], series=[{"name": "s", "values": [1]}])
    assert bad["ok"] is False and "1 values for 2 labels" in bad["error"]


async def test_renaming_a_category_and_remembering_are_reported_as_changes(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    assert (await call(toolbox, "rename_category", category="saude", new_name="Saúde e bem-estar"))["name"] == "Saúde e bem-estar"
    assert (await call(toolbox, "remember", text="Farmácia é no débito"))["note_id"] == 1
    assert [(change.line, change.entry) for change in toolbox.run.changes[1:]] == [
        ("Categoria saude renomeada para Saúde e bem-estar", None),
        ("Nota de memória registrada: Farmácia é no débito", None),
    ]


async def test_a_scheduled_task_has_nobody_to_ask_and_nothing_to_destroy(store, settings, ana):
    thread = await store.create_thread(None, None)
    task = Toolbox(store, settings, RunState(thread, None, dt.datetime.now(settings.tz)), [ana])
    assert "nobody to ask" in (await call(task, "ask_question", question="?"))["error"]
    assert "cannot delete or merge" in (await call(task, "forget", note_id=1))["error"]
    recorded = await call(task, "record_transaction", **BASE)
    assert recorded["transaction"]["person"] is None  # nobody sent it
