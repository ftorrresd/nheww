import datetime as dt
import json

import pytest

from nheww.models import OutChart, OutQuestion
from nheww.prompts import SYSTEM_PROMPT, VISION_INSTRUCTIONS
from nheww.tools import RunState, Toolbox
from tests.helpers import ANA, BRUNO, CHAT


@pytest.fixture
async def toolbox(store, settings):
    """A run answering a message Ana sent on Wednesday 2026-12-02 at 15:30."""
    ana = await store.upsert_member(ANA)
    bruno = await store.upsert_member(BRUNO)
    thread = await store.create_thread(CHAT)
    sent = dt.datetime(2026, 12, 2, 15, 30, 12, tzinfo=settings.tz)
    return Toolbox(store, settings, RunState(thread, CHAT, ana, sent), [ana, bruno])


async def call(toolbox: Toolbox, name: str, **args) -> dict:
    return json.loads(await toolbox.call(name, json.dumps(args)))


BASE = {"kind": "expense", "amount": 100, "date": "2026-12-01", "description": "Farmácia", "category": "Saúde"}


def test_schemas_are_plain_json_schema_the_provider_accepts(toolbox):
    tools = {t["function"]["name"]: t["function"] for t in toolbox.schemas}
    assert len(tools) == 13
    record = tools["record_transaction"]["parameters"]
    assert record["required"] == ["kind", "amount", "description", "category"]
    assert record["additionalProperties"] is False
    assert record["properties"]["amount"]["type"] == "number"
    assert (record["properties"]["date"]["format"], record["properties"]["time"]["format"]) == ("date", "time")
    assert record["properties"]["notes"]["type"] == "string"
    # People are an enum of who actually exists; optional fields are not wrapped in anyOf.
    assert record["properties"]["member"] == {
        "description": "Who paid or received. Empty = whoever sent the message.", "type": "string",
        "enum": ["Ana", "Bruno"],
    }
    assert set(tools["send_chart"]["parameters"]["properties"]) >= {"kind", "title", "labels", "series"}
    assert "ledger" in tools["query_ledger"]["description"]
    dumped = json.dumps(toolbox.schemas)
    assert "$ref" not in dumped and "anyOf" not in dumped and '"title":' not in dumped.replace('"title": {', "")


def test_the_model_is_instructed_in_english_and_answers_in_portuguese(toolbox):
    # Tool descriptions are English; an accented character would mean Portuguese crept back in.
    assert json.dumps(toolbox.schemas, ensure_ascii=False).isascii()
    assert all(t["function"]["description"] for t in toolbox.schemas)
    # The standing instructions are English and say which language the couple reads.
    assert SYSTEM_PROMPT.startswith("You are nheww")
    assert "Everything they read is written in natural Brazilian Portuguese" in SYSTEM_PROMPT
    # The receipt reader is told to copy the receipt, not to translate it.
    assert "do not translate them" in VISION_INSTRUCTIONS


async def test_record_defaults_to_the_sender_and_creates_the_category(toolbox, store):
    result = await call(toolbox, "record_transaction", **BASE)
    assert result["ok"] and result["category_created"] is True
    assert result["transaction"]["member"] == "Ana" and result["transaction"]["method"] == "unknown"
    other = await call(toolbox, "record_transaction", **BASE | {"amount": "1.234,56", "member": "bruno", "category": "saude"})
    assert other["transaction"]["member"] == "Bruno" and other["transaction"]["amount"] == "1234.56"
    assert other["category"] == "Saúde" and other["category_created"] is False
    assert toolbox.run.changes == [
        "Lançamento #1 registrado: Farmácia (R$ 100,00)",
        "Lançamento #2 registrado: Farmácia (R$ 1.234,56)",
    ]


NO_DATE = {k: v for k, v in BASE.items() if k != "date"}


async def test_when_it_happened_defaults_to_when_it_was_reported(toolbox, db):
    async def stored(result: dict) -> tuple[str, str, bool]:
        row = await db.fetchrow(
            "SELECT occurred_at = input_at AS same FROM transactions WHERE id = $1", result["transaction"]["id"]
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
    unknown = (await call(toolbox, "record_transaction", **BASE | {"member": "Carlos"}))["error"]
    assert unknown == "Unknown member 'Carlos'. The household members are: Ana, Bruno."
    assert "Attachment #99" in (await call(toolbox, "record_transaction", **BASE | {"receipt": 99}))["error"]
    assert "Entry #42 does not exist" in (await call(toolbox, "update_transaction", transaction_id=42, amount=1))["error"]
    assert "No field to change" in (await call(toolbox, "update_transaction", transaction_id=1))["error"]
    assert "Unknown tool" in (await call(toolbox, "launch_rocket"))["error"]
    assert "Invalid arguments" in json.loads(await toolbox.call("record_transaction", "{not json"))["error"]
    assert "greater than zero" in (await call(toolbox, "record_transaction", **BASE | {"amount": 0}))["error"]
    assert "extra" in (await call(toolbox, "record_transaction", **BASE, extra=1))["error"].lower()


async def test_update_delete_restore(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    updated = await call(toolbox, "update_transaction", transaction_id=1, amount=120.5, category="Farmácia", date="2026-11-30")
    assert (updated["transaction"]["amount"], updated["transaction"]["category"], updated["transaction"]["date"]) == ("120.50", "Farmácia", "2026-11-30")
    # A new day keeps the hour, a new hour keeps the day, and neither touches the input time.
    assert updated["transaction"]["time"] == "15:30"
    later = (await call(toolbox, "update_transaction", transaction_id=1, time="20:15"))["transaction"]
    assert (later["date"], later["time"], later["input_at"]) == ("2026-11-30", "20:15", "2026-12-02 15:30")
    assert (await call(toolbox, "delete_transaction", transaction_id=1, reason="lançado errado"))["transaction"]["status"] == "void"
    assert (await call(toolbox, "find_transactions"))["count"] == 0
    assert (await call(toolbox, "restore_transaction", transaction_id=1))["transaction"]["status"] == "confirmed"


async def test_notes_are_recorded_replaced_and_removed(toolbox, db):
    recorded = await call(toolbox, "record_transaction", **BASE, notes="presente da mãe", counterparty="Drogasil")
    assert recorded["transaction"]["notes"] == "presente da mãe"
    # Notes are searchable the way people type: without the accent.
    assert (await call(toolbox, "find_transactions", text="presente da mae"))["count"] == 1
    assert (await call(toolbox, "query_ledger", sql="SELECT notes FROM ledger WHERE search LIKE '%mae%'"))["rows"] == [["presente da mãe"]]
    replaced = await call(toolbox, "update_transaction", transaction_id=1, notes="a Ana reembolsa")
    assert replaced["transaction"]["notes"] == "a Ana reembolsa"
    assert (await call(toolbox, "find_transactions", text="presente"))["count"] == 0
    assert (await call(toolbox, "find_transactions", text="reembolsa"))["count"] == 1
    removed = await call(toolbox, "update_transaction", transaction_id=1, notes="", counterparty="")
    assert (removed["transaction"]["notes"], removed["transaction"]["counterparty"]) == (None, None)
    assert await db.fetchval("SELECT notes IS NULL AND counterparty IS NULL FROM transactions")
    assert await db.fetchval("SELECT search FROM transactions") == "farmacia"


async def test_query_ledger_reports_rejections_as_tool_errors(toolbox):
    assert (await call(toolbox, "query_ledger", sql="DELETE FROM transactions"))["ok"] is False
    assert (await call(toolbox, "query_ledger", sql="SELECT count(*) AS n FROM ledger"))["rows"] == [[0]]


async def test_only_one_question_per_run(toolbox):
    first = await call(toolbox, "ask_question", question="Pix ou cartão?", options=["Pix", "Cartão"], to="Bruno")
    assert first["ok"] is True
    assert (await call(toolbox, "ask_question", question="E a data?"))["ok"] is False
    [question] = toolbox.run.outbox
    assert isinstance(question, OutQuestion) and question.to_member.name == "Bruno"
    too_long = await call(toolbox, "ask_question", question="?", options=["x" * 41])
    assert too_long["ok"] is False


async def test_chart_is_rendered_or_the_problem_is_explained(toolbox):
    ok = await call(toolbox, "send_chart", kind="line", title="Evolução", labels=["out", "nov"], series=[{"name": "Gastos", "values": [1, 2]}])
    assert ok["ok"] is True and isinstance(toolbox.run.outbox[0], OutChart)
    bad = await call(toolbox, "send_chart", kind="bar", title="x", labels=["a", "b"], series=[{"name": "s", "values": [1]}])
    assert bad["ok"] is False and "1 values for 2 labels" in bad["error"]


async def test_category_tools_and_memory(toolbox, store):
    await call(toolbox, "record_transaction", **BASE)
    assert (await call(toolbox, "rename_category", category="saude", new_name="Saúde e bem-estar"))["name"] == "Saúde e bem-estar"
    await call(toolbox, "record_transaction", **BASE | {"category": "Remédios", "amount": 7})
    merged = await call(toolbox, "merge_categories", source="Remédios", target="Saúde e bem-estar")
    assert merged["moved"] == 1
    note = await call(toolbox, "remember", text="Farmácia é no débito")
    assert (await call(toolbox, "forget", note_id=note["note_id"]))["ok"] is True
    assert (await call(toolbox, "forget", note_id=note["note_id"]))["ok"] is False
