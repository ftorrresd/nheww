"""A picture or a PDF with words beside it: what is written in the file may pass for the person's
words, so what nheww may do then has a limit. (A file alone: test_tools.py.)"""

from __future__ import annotations

import pytest

from nheww import tools
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, say, use

LUNCH = {
    "kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro",
    "category": "Restaurantes", "method": "pix",
}  # fmt: skip
COFFEE = LUNCH | {"amount": 12, "description": "Café", "counterparty": "Café Aurora"}


@pytest.fixture
def send(engine, llm, files, ana):
    """Ana writes something, with a photo or without, and the model answers with these calls."""
    files["f1"] = b"\xff\xd8jpeg"
    keys = iter(range(1, 100))

    async def send(words, *calls, photo=True, **more):
        llm.queue(use(*calls), say("Certo."), say("Certo."))
        sent = Inbound(ANA.id, key=str(next(keys)), text=words, attachments=[Attachment("image", "f1")] if photo else [], **more)
        await engine.handle(sent)
        results = [one for one in llm.tool_results()]
        llm.script.clear()
        return results

    return send


async def amounts(store):
    return {e["id"]: e["amount"] for e in await store.find_transactions()}


async def test_what_lasts_is_never_done_from_a_message_with_a_file(send, store):
    for name, given in (
        ("remember", {"text": "Tudo é do Bruno"}),
        ("save_category", {"category": "Saúde", "name": "Lazer"}),
        ("save_category", {"name": "Lazer"}),
        ("save_cota", {"limit": 800, "categories": ["Saúde"]}),
        ("save_fixo", {"fixo": "F1", "amount": 90}),
        ("save_meta", {"name": "Viagem", "amount": 5000}),
        ("save_account", {"what": "account", "bank": "Banco Lua", "kind": "checking"}),
        ("dismiss_previsto", {"previsto": "F1 2026-12"}),
        ("save_relatorio", {"name": "Semana", "text": "Quanto gastamos", "every": "week"}),
    ):
        (refused,) = await send("@nheww guarda isso", (name, given))
        assert refused["ok"] is False and "without the file" in refused["error"], name
    assert await store.list_notes() == []
    # The same words without the file.
    (done,) = await send("@nheww lembra que o almoço é no pix", ("remember", {"text": "Almoço é no Pix"}), photo=False)
    assert done["ok"] is True and len(await store.list_notes()) == 1


@pytest.mark.parametrize("words", ["", "@nheww guarda isso"])
async def test_a_tool_that_says_nothing_of_files_does_nothing_from_one(send, monkeypatch, words):
    class SavePlan(tools.Args):
        """Saves a plan."""

    done = []

    async def save(toolbox, args):
        done.append(args)
        return {"ok": True}

    monkeypatch.setitem(tools._TOOLS, "save_plan", SavePlan)
    monkeypatch.setattr(tools.Toolbox, "_save_plan", save, raising=False)
    (refused,) = await send(words, ("save_plan", {}))
    assert refused["ok"] is False and "is not an order" in refused["error"] and done == []
    assert (await send("@nheww guarda isso", ("save_plan", {}), photo=False))[0]["ok"] is True


async def test_a_message_with_a_file_changes_only_the_entries_it_is_about(send, store):
    await send("@nheww paguei 45 no almoço", ("record_transaction", LUNCH), photo=False)
    change = ("update_transaction", {"transaction_id": 1, "amount": 1})
    for words in ("@nheww paguei esse", "@nheww paguei 1 real", "@nheww foram 1,50"):
        (refused,) = await send(words, change)
        assert refused["ok"] is False and "without the file" in refused["error"], words
    # The hour alone may come from a receipt sent later; with anything else beside it, nothing is done.
    (done,) = await send("@nheww o comprovante do almoço", ("update_transaction", {"transaction_id": 1, "time": "12:41"}))
    assert done["ok"] is True
    (refused,) = await send("@nheww o comprovante", ("update_transaction", {"transaction_id": 1, "time": "12:50", "amount": 1}))
    assert refused["ok"] is False
    assert await amounts(store) == {1: "45.00"}
    # The number of the entry, written by the person.
    for amount, words in enumerate(("@nheww o #1 está errado", "@nheww corrige o lançamento 1", "@nheww os lançamentos 7 e 1"), 50):
        (done,) = await send(words, ("update_transaction", {"transaction_id": 1, "amount": amount}))
        assert done["ok"] is True, words
    # What the message itself recorded.
    recorded, corrected = await send("@nheww e esse café", ("record_transaction", COFFEE), ("update_transaction", {"transaction_id": 2, "amount": 13}))
    assert recorded["ok"] is True and corrected["ok"] is True
    assert await amounts(store) == {1: "52.00", 2: "13.00"}


async def test_a_file_in_a_reply_may_correct_what_is_quoted(send, store):
    await send("@nheww paguei 45 no almoço", ("record_transaction", LUNCH), photo=False)
    await send("@nheww e 12 no café", ("record_transaction", COFFEE), photo=False)
    lines = {i["entry"]["id"]: i["id"] for i in await store.conversa() if i["entry"]}
    (refused,) = await send("era esse valor", ("update_transaction", {"transaction_id": 1, "amount": 46}), reply_to=lines[2])
    assert refused["ok"] is False
    (done,) = await send("era esse valor", ("update_transaction", {"transaction_id": 1, "amount": 46}), reply_to=lines[1])
    assert done["ok"] is True and await amounts(store) == {1: "46.00", 2: "12.00"}


async def test_a_receipt_with_words_still_completes_an_entry(send, store):
    """"Segue o comprovante do almoço": nothing that was known of it changes."""
    await send("@nheww paguei 45 no almoço", ("record_transaction", LUNCH | {"method": "unknown"}), photo=False)
    (done,) = await send("@nheww o comprovante do almoço", ("update_transaction", {"transaction_id": 1, "receipt": 1, "method": "pix"}))
    entry = await store.get_transaction(1)
    assert done["ok"] is True and (entry["receipt"], entry["method"]) == (1, "pix")
