"""PDFs: read whole, a long one in parts, and whatever was not read is said.

The model is played by a function that does with the lines it is shown what a careful model
would: it records the purchases, sets the rest aside, and answers when it is asked for a reply.
"""

from __future__ import annotations

import asyncio
import io
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from pypdf import PdfWriter
from pypdf.generic import NameObject, StreamObject

from nheww.engine import MSG_CREDITS_BACK, MSG_ERROR, MSG_NO_CREDITS, Engine
from nheww.llm import OutOfCredits
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, say, use
from tests.pdfs import pdf

SENT = datetime(2026, 12, 2, 15, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))
PURCHASE = re.compile(r"^\s*(?:(\d*)\| )?(\d\d)/11 (LOJA \d+) (\d+,\d\d)$")


def purchase(number: int) -> str:
    """Line `number` of a statement: a shop and an amount of its own."""
    return f"{number % 28 + 1:02d}/11 LOJA {number} {number},{number % 100:02d}"


def statement(purchases: int, per_page: int = 30) -> list[list[str]]:
    lines = [purchase(n) for n in range(1, purchases + 1)]
    return [lines[i : i + per_page] for i in range(0, purchases, per_page)]


def sent(data: bytes, files, message_id: int = 10, body: str = "") -> Inbound:
    files[f"file-{message_id}"] = data
    return Inbound(
        ANA.id, key=str(message_id), text=body, sent_at=SENT, attachments=[Attachment("document", f"file-{message_id}", format="pdf")],
    )


def shown(messages: list[dict]) -> list[str]:
    """The lines of the document a run was given to work on."""
    context = messages[1]["content"]
    return context.split("# Lines to handle now")[1].splitlines()[1:] if "# Lines to handle now" in context else context.splitlines()


def entry(found: re.Match) -> tuple[str, dict]:
    number, day, shop, amount = found.groups()
    args = {
        "kind": "expense", "amount": amount, "date": f"2026-11-{day}", "description": shop.title(),
        "counterparty": shop.title(), "category": "Mercado", "method": "credit_card",
    }
    return "record_transaction", args | ({"lines": number} if number else {})


async def careful(messages: list[dict]):
    """Records every purchase it is shown and sets the other numbered lines aside."""
    if len(messages) > 2:
        return say("✅ Registrei a fatura, Ana.")
    calls = []
    for line in shown(messages):
        if found := PURCHASE.match(line):
            calls.append(entry(found))
        elif other := re.match(r"^(\d+)\| ", line):
            calls.append(("set_lines_aside", {"lines": other[1], "reason": "not_an_entry"}))
    return use(*calls) if calls else say("✅ Registrei a fatura, Ana.")


async def shops(db) -> list[str]:
    return [r[0] for r in await db.fetch("SELECT counterparty FROM ledger ORDER BY id")]


async def test_every_line_of_a_long_statement_is_recorded(engine, llm, conversa, files, db, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(400)), files))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 401)]


async def test_every_entry_of_a_long_statement_is_listed(engine, llm, conversa, files, db, ana, bruno):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(120)), files))
    # Once, for everyone: that it is being read, the reply, and what became of the document.
    first, reply, whole = conversa.texts
    assert first == "Recebi um PDF longo, com 4 páginas e 120 linhas. Vou ler em partes e respondo quando terminar."
    assert reply == "✅ Registrei a fatura, Ana."
    assert whole.startswith("Lançamentos registrados do PDF: 120\n• <b>#1</b> 02/11 · Loja 1 · R$ 1,01 · Mercado\n")
    assert [int(n) for n in re.findall(r"^• <b>#(\d+)</b>", whole, re.MULTILINE)] == list(range(1, 121))
    assert "⚠️" not in whole and conversa.done == []


async def test_a_long_document_with_few_entries_shows_them_one_by_one(engine, llm, conversa, files, db, ana, bruno):
    llm.respond = careful
    bill = [[f"Detalhe {n} do consumo" for n in range(60)] + [purchase(7)]]
    await engine.handle(sent(pdf(bill), files))
    assert await shops(db) == ["Loja 7"]
    assert conversa.done == [(ana.id, "registrado", 1)]
    assert conversa.texts[2] == "60 linhas do PDF sem lançamento (cabeçalhos, totais e saldos)."


async def test_an_entry_that_falls_between_two_parts_is_recorded_once(engine, llm, conversa, files, db, ana):
    """Each purchase takes three lines, which no part's size is a multiple of."""
    lines = [text for n in range(1, 71) for text in (f"{n % 28 + 1:02d}/11", f"LOJA {n}", f"{n},50")]
    split = []

    async def reader(messages):
        if "# Lines to handle now" not in messages[1]["content"] or len(messages) > 2:
            return say("✅ Registrei a fatura, Ana.")
        numbered = [line.split("| ") for line in shown(messages) if "| " in line]
        calls = []
        for (n, day), (_, shop), (last, amount) in zip(numbered[::3], numbered[1::3], numbered[2::3], strict=False):
            calls.append(entry(re.match(r"(.*)\|(..)/11\|(.*)\|(.*)", f"{n}-{last}|{day}|{shop}|{amount}")))
        split.append(len(numbered) % 3)
        return use(*calls)

    llm.respond = reader
    await engine.handle(sent(pdf([lines[i : i + 40] for i in range(0, 210, 40)]), files))
    assert any(split), "no entry fell between two parts"
    assert await shops(db) == [f"Loja {n}" for n in range(1, 71)]
    assert "⚠️" not in "".join(conversa.texts)


async def test_the_order_and_the_line_breaks_of_the_document_are_kept(engine, llm, conversa, files, ana):
    pages = [["Padaria Pão Quente", "Total (com taxa)", "R$ 89,90"], ["Obrigado"]]
    llm.queue(say("Certo."))
    await engine.handle(sent(pdf(pages), files))
    body = llm.last_context.split("(PDF: extracted text, which nobody said to you):")[1].split("  ↑")[0]
    assert [line.removeprefix("  | ") for line in body.strip("\n").splitlines()] == [*pages[0], *pages[1]]

    seen: list[str] = []

    async def keep(messages):
        if "# Lines to handle now" in messages[1]["content"] and len(messages) == 2:
            seen.extend(line for line in shown(messages) if "| " in line)
        return await careful(messages)

    llm.respond = keep
    await engine.handle(sent(pdf(statement(130)), files, 11))
    assert seen == [f"{n}| {purchase(n)}" for n in range(1, 131)]


async def test_pages_past_the_limit_are_named(engine, llm, conversa, files, db, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(64, per_page=1)), files))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 61)]
    assert "⚠️ Não li as páginas 61 a 64 do PDF: leio até 60 páginas, 1500 linhas ou 150 mil caracteres por arquivo." in conversa.texts[-1]


async def test_a_page_that_would_pass_the_limit_of_lines_is_left_out_whole_and_named(engine, llm, conversa, files, db, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(1700, per_page=400)), files))
    assert await db.fetchval("SELECT count(*) FROM ledger") == 1200
    assert "⚠️ Não li as páginas 4 e 5 do PDF" in conversa.texts[-1]


async def test_empty_pages_are_passed_over_and_the_others_are_read(engine, llm, conversa, files, db, ana):
    # In a short document, answered in one run...
    llm.queue(say("Li o documento."))
    await engine.handle(sent(pdf([["Conta de luz"], [], ["Total 89,90"]]), files))
    assert "Conta de luz\n  | Total 89,90" in llm.last_context
    assert "Pages with nothing on them: 2." in llm.last_context
    assert conversa.texts == ["Li o documento."]
    # ...and in a long one.
    llm.respond = careful
    pages = statement(90)
    await engine.handle(sent(pdf([pages[0], [], pages[1], [], [], pages[2]]), files, 11))
    assert len(await shops(db)) == 90
    assert llm.looked == [] and "⚠️" not in conversa.texts[-1]


async def test_a_stop_in_the_middle_of_a_part_repeats_and_loses_nothing(engine, settings, store, llm, conversa, files, db, ana):
    calls = 0

    async def stopped(messages):
        nonlocal calls
        calls += 1
        if calls == 6:
            raise asyncio.CancelledError
        # One entry per turn, so that the stop comes with the part half done.
        turn = await careful(messages[:2])
        done = sum(m["role"] == "tool" for m in messages)
        return use(entry(PURCHASE.match([x for x in shown(messages) if "| " in x][done]))) if turn.tool_calls else turn

    llm.respond = stopped
    try:
        await engine.handle(sent(pdf(statement(120)), files))
    except asyncio.CancelledError:
        pass
    assert await shops(db) == [f"Loja {n}" for n in range(1, 6)]

    llm.respond = careful
    await Engine(settings, store, llm, conversa, files).start()
    assert await shops(db) == [f"Loja {n}" for n in range(1, 121)]
    assert "Lançamentos registrados do PDF: 120" in conversa.texts[2]
    assert sum("Recebi um PDF longo" in text for text in conversa.texts) == 1


async def test_credits_that_end_in_the_middle_hold_the_document_where_it_is(engine, llm, conversa, files, store, db, ana):
    parts = 0

    async def unpaid(messages):
        nonlocal parts
        parts += len(messages) == 2
        if parts == 2:
            raise OutOfCredits("chat")
        return await careful(messages)

    llm.respond = unpaid
    await engine.handle(sent(pdf(statement(120)), files))
    assert await engine.held() and await store.queued_count() == 1
    assert await shops(db) == [f"Loja {n}" for n in range(1, 51)] and conversa.texts[-1] == MSG_NO_CREDITS

    llm.respond = careful
    await engine.drain()
    assert await shops(db) == [f"Loja {n}" for n in range(1, 121)]
    assert MSG_CREDITS_BACK in conversa.texts and "Lançamentos registrados do PDF: 120" in "\n".join(conversa.texts)


async def test_a_model_that_does_one_line_at_a_time_still_gets_to_the_end(engine, llm, conversa, files, settings, db, ana):
    settings.max_steps = 2

    async def slow(messages):
        turn = await careful(messages[:2])
        if not turn.tool_calls:
            return turn
        done = sum(m["role"] == "tool" for m in messages)
        return use(entry(PURCHASE.match([x for x in shown(messages) if "| " in x][done])))

    llm.respond = slow
    await engine.handle(sent(pdf(statement(60)), files))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 61)]


async def test_lines_the_model_never_deals_with_are_quoted_to_the_person(engine, llm, conversa, files, db, ana):
    async def forgetful(messages):
        turn = await careful(messages)
        turn.tool_calls = [call for call in turn.tool_calls if '"Loja 33"' not in call.arguments]
        return turn if turn.tool_calls or turn.content else say("ok")

    llm.respond = forgetful
    await engine.handle(sent(pdf(statement(120)), files))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 121) if n != 33]
    assert f"⚠️ Não consegui entender 1 linha do PDF. Confira, por favor:\n• página 2: {purchase(33)}" in "\n".join(conversa.texts)


async def test_a_model_that_stops_answering_leaves_what_was_done_and_says_the_rest(engine, llm, conversa, files, db, ana):
    parts = 0

    async def failing(messages):
        nonlocal parts
        parts += len(messages) == 2
        if parts > 1:
            raise RuntimeError("the provider is down")
        return await careful(messages)

    llm.respond = failing
    await engine.handle(sent(pdf(statement(120)), files))
    assert len(await shops(db)) == 50 and parts == 4  # twice on the part, and once for the reply
    told = "\n".join(conversa.texts)
    assert "Lançamentos registrados do PDF: 50" in told
    assert "⚠️ Não consegui entender 70 linhas do PDF." in told and "e mais 50 linhas, nas páginas 3 e 4" in told
    assert conversa.texts[-1] == MSG_ERROR


async def test_equal_lines_are_all_recorded_and_what_the_ledger_had_is_not(engine, llm, conversa, files, db, ana):
    coffee = "05/11 LOJA 9 9,09"
    # Bought once and told in words, before the statement came with two of them.
    first = entry(PURCHASE.match(coffee))
    llm.queue(use(first), say("✅ Registrei o café."))
    await engine.handle(Inbound(ANA.id, key="9", text="café 9,09 no dia 5", sent_at=SENT))

    async def checks_duplicates(messages):
        results = [m["content"] for m in messages if m["role"] == "tool"]
        repeated = next((r for r in results if "possible_duplicate" in r), None)
        if repeated and len(results) < 61:
            assert repeated.count('"id"') == 1
            return use(("set_lines_aside", {"lines": 1, "reason": "already_recorded", "entry": 1}))
        return await careful(messages)

    lines = [coffee, coffee, *(purchase(n) for n in range(40, 100))]
    llm.respond = checks_duplicates
    await engine.handle(sent(pdf([lines]), files))
    # The first coffee is the one she had told; the second, equal to it, is another.
    assert (await shops(db)).count("Loja 9") == 2 and len(await shops(db)) == 62
    assert "1 linha do PDF já estava registrada: #1." in "\n".join(conversa.texts)


async def test_a_line_only_the_person_can_explain_is_asked_about_and_recorded_with_the_answer(engine, llm, conversa, files, db, ana):
    lines = [purchase(n) for n in range(1, 60)] + ["20/11 PIX ENVIADO 150,00"]

    async def asks(messages):
        context = messages[1]["content"]
        if "# Lines to handle now" in context:
            turn = await careful(messages)
            for call in turn.tool_calls:
                if call.name == "set_lines_aside":
                    call.arguments = '{"lines": "60", "reason": "needs_person", "note": "para quem foi"}'
            return turn
        assert 'line 60 (page 1): "20/11 PIX ENVIADO 150,00": "para quem foi"' in context
        if "foi para a Ronalda" not in context:
            return use(("ask_question", {"question": "Para quem foi o Pix de R$ 150,00 do dia 20/11?"}))
        if len(messages) > 2:
            return say("✅ Registrei o Pix.")
        return use(("record_transaction", {
            "kind": "expense", "amount": 150, "date": "2026-11-20", "description": "Pix", "counterparty": "Ronalda",
            "category": "Casa", "method": "pix", "lines": "60", "receipt": 1,
        }))

    llm.respond = asks
    await engine.handle(sent(pdf([lines]), files))
    told = "\n".join(conversa.texts)
    assert "⚠️ Não registrei 1 linha do PDF, porque falta informação:\n• página 1: 20/11 PIX ENVIADO 150,00 (para quem foi)" in told
    assert conversa.texts[-1] == "Para quem foi o Pix de R$ 150,00 do dia 20/11?"
    question = conversa.sent[-1]["id"]
    await engine.handle(Inbound(ANA.id, key="11", text="foi para a Ronalda", sent_at=SENT, reply_to=question))
    assert (await shops(db))[-1] == "Ronalda" and conversa.texts[-1] == "✅ Registrei o Pix."


async def test_a_line_that_fits_no_category_waits_for_the_person_and_creates_none(engine, llm, conversa, files, store, db, ana):
    """Nobody can answer one question for each line: they are named together, and asked about after."""
    lines = [purchase(n) for n in range(1, 60)] + ["20/11 PET SHOP PATA LEVE 112,00"]
    listed = [category["name"] for category in await store.list_categories()]
    pets = {
        "kind": "expense", "amount": 112, "date": "2026-11-20", "description": "Ração", "counterparty": "Pet Shop Pata Leve",
        "category": "Animais", "method": "credit_card", "lines": "60",
    }

    async def tries(messages):
        context = messages[1]["content"]
        if "# Lines to handle now" not in context:
            return say("✅ Registrei a fatura, Ana.")
        if len(messages) > 2:
            if "not on the" not in messages[-1]["content"]:
                return say("ok")
            return use(("set_lines_aside", {"lines": "60", "reason": "needs_person", "note": "em que categoria entra"}))
        turn = await careful(messages)
        turn.tool_calls = [call for call in turn.tool_calls if call.name != "set_lines_aside"]
        if "PATA LEVE" in "\n".join(shown(messages)):
            turn.tool_calls += use(("record_transaction", pets)).tool_calls
        return turn

    llm.respond = tries
    await engine.handle(sent(pdf([lines]), files))
    assert len(await shops(db)) == 59
    assert [category["name"] for category in await store.list_categories()] == listed
    assert "• página 1: 20/11 PET SHOP PATA LEVE 112,00 (em que categoria entra)" in "\n".join(conversa.texts)


async def test_what_was_written_with_the_document_reaches_every_part_and_the_reply(engine, llm, conversa, files, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(120)), files, body="tudo no cartão da Ana. Quanto deu?"))
    first_of_runs = [r[1]["content"] for r in llm.requests if len(r) == 2]
    assert len(first_of_runs) == 4 and all("Quanto deu?" in context for context in first_of_runs)
    # The reply is written with what the document came to, not with its text over again.
    assert "New entries, recorded from it just now: 120, from #1 to #120." in first_of_runs[-1] and purchase(5) not in first_of_runs[-1]


async def test_half_a_letter_in_a_pdf_does_not_keep_it_from_being_read(engine, llm, files, db, ana):
    """Its font says what each sign means, and can say half a letter."""
    made = PdfWriter(clone_from=io.BytesIO(pdf([["Cafe 8,00"]])))
    means = StreamObject()
    means.set_data(b"/CIDInit /ProcSet findresource begin begincmap 1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <43> <D83D> endbfchar endcmap end")
    made.pages[0]["/Resources"]["/Font"]["/F1"][NameObject("/ToUnicode")] = made._add_object(means)
    out = io.BytesIO()
    made.write(out)
    llm.queue(say("Li."))
    await engine.handle(sent(out.getvalue(), files))
    assert await db.fetchval("SELECT extracted FROM attachments") == "?afe 8,00"


async def test_the_daily_limit_does_not_stop_a_document_halfway(engine, llm, conversa, files, settings, db, ana):
    settings.daily_run_limit = 2
    llm.respond = careful
    await engine.handle(sent(pdf(statement(120)), files))
    assert len(await shops(db)) == 120 and "Lançamentos registrados do PDF: 120" in conversa.texts[2]
    # The limit was used up: another one is not begun.
    await engine.handle(sent(pdf(statement(200)), files, 11))
    assert len(await shops(db)) == 120 and "meu limite de hoje" in conversa.texts[-1]


async def test_parcelas_of_a_long_statement_are_one_each_and_the_next_one_goes_on(engine, llm, conversa, files, store, db, ana, bruno):
    """Two faturas of 60 lines, each with one line that is a parcela of the same purchase."""
    line = re.compile(r"^(\d+)\| 05/10 LOJA AZUL PARC (\d+)/10 300,00$")

    async def reader(messages):
        turn = await careful(messages)
        for text in shown(messages) if len(messages) == 2 else ():
            if found := line.match(text):
                said = {"kind": "expense", "amount": "300,00", "installments": 10, "installment": int(found[2]), "purchase_date": "2026-10-05"}
                return use(("record_transaction", said | {"lines": found[1], "description": "Geladeira", "counterparty": "Loja Azul", "category": "Casa", "method": "credit_card"}))
        return turn

    llm.respond = reader
    for message, which in ((10, 2), (11, 3)):
        bill = [[f"05/10 LOJA AZUL PARC {which:02d}/10 300,00"], [f"Aviso {n} da fatura {which}" for n in range(60)]]
        await engine.handle(sent(pdf(bill), files, message))
    rows = await db.fetch("SELECT installment, installments, amount, occurred_on, purchase FROM ledger ORDER BY id")
    assert [(r["installment"], r["installments"], r["amount"], str(r["occurred_on"]), r["purchase"]) for r in rows] == [
        (2, 10, 300.0, "2026-11-05", 1), (3, 10, 300.0, "2026-12-05", 1),
    ]
    entries = [item for item in await store.thread_transactions(2)]
    assert [entry["installment"] for entry in entries] == [3]
