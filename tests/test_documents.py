"""PDFs: read whole, a long one in parts, and whatever was not read is said.

The model is played by a function that does with the lines it is shown what a careful model
would: it records the purchases, sets the rest aside, and answers when it is asked for a reply.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from nheww.engine import MSG_CREDITS_BACK, MSG_ERROR, MSG_NO_CREDITS, Engine
from nheww.llm import OutOfCredits
from nheww.models import Attachment, Inbound
from tests.helpers import ANA, say, use
from tests.pdfs import pdf

SENT = datetime(2026, 12, 2, 15, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))
PURCHASE = re.compile(r"^\s*(?:(\d+)\| )?(\d\d)/11 (LOJA \d+) (\d+,\d\d)$")


def purchase(number: int) -> str:
    """Line `number` of a statement: a shop and an amount of its own."""
    return f"{number % 28 + 1:02d}/11 LOJA {number} {number},{number % 100:02d}"


def statement(purchases: int, per_page: int = 30) -> list[list[str]]:
    lines = [purchase(n) for n in range(1, purchases + 1)]
    return [lines[i : i + per_page] for i in range(0, purchases, per_page)]


def sent(data: bytes, transport, message_id: int = 10, body: str = "") -> Inbound:
    transport.files[f"file-{message_id}"] = data
    return Inbound(
        chat_id=ANA.telegram_id, sender=ANA, message_id=message_id, text=body, sent_at=SENT,
        attachments=[Attachment("pdf", f"file-{message_id}", f"unique-{message_id}")],
    )


def shown(messages: list[dict]) -> list[str]:
    """The lines of the document a run was given to work on."""
    context = messages[1]["content"]
    return context.split("# Lines to handle now")[1].splitlines()[1:] if "# Lines to handle now" in context else context.splitlines()


def entry(found: re.Match) -> tuple[str, dict]:
    number, day, shop, amount = found.groups()
    args = {
        "kind": "expense", "amount": amount, "date": f"2026-11-{day}", "description": shop.title(),
        "counterparty": shop.title(), "category": "Compras", "method": "credit_card",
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


async def test_every_line_of_a_long_statement_is_recorded(engine, llm, transport, db, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(400)), transport))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 401)]


async def test_the_person_is_shown_every_entry_and_the_others_are_told_how_many(engine, llm, transport, db, ana, bruno):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(120)), transport))
    first, *reply = transport.raw_to(111)
    assert first == "Recebi um PDF longo, com 4 páginas e 120 linhas. Vou ler em partes e respondo quando terminar."
    whole = "\n".join(reply)
    assert whole.startswith("✅ Registrei a fatura, Ana.\n\nLançamentos registrados do PDF: 120\n• <b>#1</b> 02/11 · Loja 1 · R$ 1,01 · Compras\n")
    assert [int(n) for n in re.findall(r"^• <b>#(\d+)</b>", whole, re.MULTILINE)] == list(range(1, 121))
    assert all(len(message) < 4096 for message in reply) and "⚠️" not in whole
    assert transport.raw_to(222) == ["<b>Ana</b>\n✅ 120 lançamentos registrados de um PDF"]


async def test_a_long_document_with_few_entries_shows_them_as_cards(engine, llm, transport, db, ana, bruno):
    llm.respond = careful
    bill = [[f"Detalhe {n} do consumo" for n in range(60)] + [purchase(7)]]
    await engine.handle(sent(pdf(bill), transport))
    assert await shops(db) == ["Loja 7"]
    assert [card["chat"] for card in transport.cards] == [111, 222]
    assert "60 linhas do PDF sem lançamento (cabeçalhos, totais e saldos)." in transport.texts[1]


async def test_an_entry_that_falls_between_two_parts_is_recorded_once(engine, llm, transport, db, ana):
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
    await engine.handle(sent(pdf([lines[i : i + 40] for i in range(0, 210, 40)]), transport))
    assert any(split), "no entry fell between two parts"
    assert await shops(db) == [f"Loja {n}" for n in range(1, 71)]
    assert "⚠️" not in "".join(transport.texts)


async def test_the_order_and_the_line_breaks_of_the_document_are_kept(engine, llm, transport, ana):
    pages = [["Padaria Pão Quente", "Total (com taxa)", "R$ 89,90"], ["Obrigado"]]
    llm.queue(say("Certo."))
    await engine.handle(sent(pdf(pages), transport))
    body = llm.last_context.split("(PDF: extracted text):")[1].split('"""')[1]
    assert [line.strip() for line in body.strip().splitlines()] == [*pages[0], *pages[1]]

    seen: list[str] = []

    async def keep(messages):
        if "# Lines to handle now" in messages[1]["content"] and len(messages) == 2:
            seen.extend(line for line in shown(messages) if "| " in line)
        return await careful(messages)

    llm.respond = keep
    await engine.handle(sent(pdf(statement(130)), transport, 11))
    assert seen == [f"{n}| {purchase(n)}" for n in range(1, 131)]


async def test_pages_past_the_limit_are_named(engine, llm, transport, db, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(64, per_page=1)), transport))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 61)]
    assert "⚠️ Não li as páginas 61 a 64 do PDF: leio até 60 páginas ou 1500 linhas por arquivo." in transport.texts[-1]


async def test_a_page_that_would_pass_the_limit_of_lines_is_left_out_whole_and_named(engine, llm, transport, db, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(1700, per_page=400)), transport))
    assert await db.fetchval("SELECT count(*) FROM ledger") == 1200
    assert "⚠️ Não li as páginas 4 e 5 do PDF" in transport.texts[-1]


async def test_scanned_pages_are_named_and_the_others_are_read(engine, llm, transport, db, ana):
    # In a short document, answered in one run...
    llm.queue(say("✅ Li o documento."))
    await engine.handle(sent(pdf([["Conta de luz"], [], ["Total 89,90"]]), transport))
    assert "Conta de luz\n  Total 89,90" in llm.last_context
    assert "Pages with no readable text (scanned or empty): 2." in llm.last_context
    assert transport.texts == [
        "✅ Li o documento.\n\n⚠️ A página 2 do PDF não tem texto legível (parece digitalizada ou em branco). "
        "Se houver algo a registrar, envie uma foto, por favor."
    ]
    # ...and in a long one.
    llm.respond = careful
    pages = statement(90)
    await engine.handle(sent(pdf([pages[0], [], pages[1], [], [], pages[2]]), transport, 11))
    assert len(await shops(db)) == 90
    assert "⚠️ As páginas 2, 4 e 5 do PDF não têm texto legível" in transport.texts[-1]


async def test_a_stop_in_the_middle_of_a_part_repeats_and_loses_nothing(engine, settings, store, llm, transport, db, ana):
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
        await engine.handle(sent(pdf(statement(120)), transport))
    except asyncio.CancelledError:
        pass
    assert await shops(db) == [f"Loja {n}" for n in range(1, 6)]

    llm.respond = careful
    await Engine(settings, store, llm, transport).start()
    assert await shops(db) == [f"Loja {n}" for n in range(1, 121)]
    assert "Lançamentos registrados do PDF: 120" in transport.texts[1]
    assert sum("Recebi um PDF longo" in text for text in transport.texts) == 1


async def test_credits_that_end_in_the_middle_hold_the_document_where_it_is(engine, llm, transport, store, db, ana):
    parts = 0

    async def unpaid(messages):
        nonlocal parts
        parts += len(messages) == 2
        if parts == 2:
            raise OutOfCredits("chat")
        return await careful(messages)

    llm.respond = unpaid
    await engine.handle(sent(pdf(statement(120)), transport))
    assert await engine.held() and await store.queued_count() == 1
    assert await shops(db) == [f"Loja {n}" for n in range(1, 51)] and transport.texts[-1] == MSG_NO_CREDITS

    llm.respond = careful
    await engine.drain()
    assert await shops(db) == [f"Loja {n}" for n in range(1, 121)]
    assert MSG_CREDITS_BACK in transport.texts and "Lançamentos registrados do PDF: 120" in "\n".join(transport.texts)


async def test_a_model_that_does_one_line_at_a_time_still_gets_to_the_end(engine, llm, transport, settings, db, ana):
    settings.max_steps = 2

    async def slow(messages):
        turn = await careful(messages[:2])
        if not turn.tool_calls:
            return turn
        done = sum(m["role"] == "tool" for m in messages)
        return use(entry(PURCHASE.match([x for x in shown(messages) if "| " in x][done])))

    llm.respond = slow
    await engine.handle(sent(pdf(statement(60)), transport))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 61)]


async def test_lines_the_model_never_deals_with_are_quoted_to_the_person(engine, llm, transport, db, ana):
    async def forgetful(messages):
        turn = await careful(messages)
        turn.tool_calls = [call for call in turn.tool_calls if '"Loja 33"' not in call.arguments]
        return turn if turn.tool_calls or turn.content else say("ok")

    llm.respond = forgetful
    await engine.handle(sent(pdf(statement(120)), transport))
    assert await shops(db) == [f"Loja {n}" for n in range(1, 121) if n != 33]
    assert f"⚠️ Não consegui tratar 1 linha do PDF. Confira, por favor:\n• página 2: {purchase(33)}" in "\n".join(transport.texts)


async def test_a_model_that_stops_answering_leaves_what_was_done_and_says_the_rest(engine, llm, transport, db, ana):
    parts = 0

    async def failing(messages):
        nonlocal parts
        parts += len(messages) == 2
        if parts > 1:
            raise RuntimeError("the provider is down")
        return await careful(messages)

    llm.respond = failing
    await engine.handle(sent(pdf(statement(120)), transport))
    assert len(await shops(db)) == 50 and parts == 4  # twice on the part, and once for the reply
    told = "\n".join(transport.texts)
    assert "Lançamentos registrados do PDF: 50" in told
    assert "⚠️ Não consegui tratar 70 linhas do PDF." in told and "e mais 50 linhas, nas páginas 3 e 4" in told
    assert transport.texts[-1] == MSG_ERROR


async def test_equal_lines_are_all_recorded_and_what_the_ledger_had_is_not(engine, llm, transport, db, ana):
    coffee = "05/11 LOJA 9 9,09"
    # Bought once and told in words, before the statement came with two of them.
    first = entry(PURCHASE.match(coffee))
    llm.queue(use(first), say("✅ Registrei o café."))
    await engine.handle(Inbound(chat_id=111, sender=ANA, message_id=9, text="café 9,09 no dia 5", sent_at=SENT))

    async def checks_duplicates(messages):
        results = [m["content"] for m in messages if m["role"] == "tool"]
        repeated = next((r for r in results if "possible_duplicate" in r), None)
        if repeated and len(results) < 61:
            assert repeated.count('"id"') == 1
            return use(("set_lines_aside", {"lines": 1, "reason": "already_recorded", "entry": 1}))
        return await careful(messages)

    lines = [coffee, coffee, *(purchase(n) for n in range(40, 100))]
    llm.respond = checks_duplicates
    await engine.handle(sent(pdf([lines]), transport))
    # The first coffee is the one she had told; the second, equal to it, is another.
    assert (await shops(db)).count("Loja 9") == 2 and len(await shops(db)) == 62
    assert "1 linha do PDF já estava registrada: #1." in "\n".join(transport.texts)


async def test_a_line_only_the_person_can_explain_is_asked_about_and_recorded_with_the_answer(engine, llm, transport, db, ana):
    lines = [purchase(n) for n in range(1, 60)] + ["20/11 PIX ENVIADO 150,00"]

    async def asks(messages):
        context = messages[1]["content"]
        if "# Lines to handle now" in context:
            turn = await careful(messages)
            for call in turn.tool_calls:
                if call.name == "set_lines_aside":
                    call.arguments = '{"lines": "60", "reason": "needs_person", "note": "para quem foi"}'
            return turn
        assert 'line 60 (page 1): "20/11 PIX ENVIADO 150,00": para quem foi' in context
        if "foi para a Ronalda" not in context:
            return use(("ask_question", {"question": "Para quem foi o Pix de R$ 150,00 do dia 20/11?"}))
        if len(messages) > 2:
            return say("✅ Registrei o Pix.")
        return use(("record_transaction", {
            "kind": "expense", "amount": 150, "date": "2026-11-20", "description": "Pix", "counterparty": "Ronalda",
            "category": "Diarista", "method": "pix", "lines": "60", "receipt": 1,
        }))

    llm.respond = asks
    await engine.handle(sent(pdf([lines]), transport))
    told = "\n".join(transport.texts)
    assert "⚠️ Não registrei 1 linha do PDF, por falta de informação:\n• página 1: 20/11 PIX ENVIADO 150,00 (para quem foi)" in told
    assert transport.texts[-1] == "Para quem foi o Pix de R$ 150,00 do dia 20/11?"
    question = transport.sent[-1]["id"]
    await engine.handle(Inbound(chat_id=111, sender=ANA, message_id=11, text="foi para a Ronalda", sent_at=SENT, reply_to_message_id=question))
    assert (await shops(db))[-1] == "Ronalda" and transport.texts[-1] == "✅ Registrei o Pix."


async def test_what_was_written_with_the_document_reaches_every_part_and_the_reply(engine, llm, transport, ana):
    llm.respond = careful
    await engine.handle(sent(pdf(statement(120)), transport, body="tudo no cartão da Ana. Quanto deu?"))
    first_of_runs = [r[1]["content"] for r in llm.requests if len(r) == 2]
    assert len(first_of_runs) == 4 and all("Quanto deu?" in context for context in first_of_runs)
    # The reply is written with what the document came to, not with its text over again.
    assert "Entries recorded from it: 120, from #1 to #120." in first_of_runs[-1] and purchase(5) not in first_of_runs[-1]


async def test_the_daily_limit_does_not_stop_a_document_halfway(engine, llm, transport, settings, db, ana):
    settings.daily_run_limit = 2
    llm.respond = careful
    await engine.handle(sent(pdf(statement(120)), transport))
    assert len(await shops(db)) == 120 and "Lançamentos registrados do PDF: 120" in transport.texts[1]
    # The limit was used up: another one is not begun.
    await engine.handle(sent(pdf(statement(200)), transport, 11))
    assert len(await shops(db)) == 120 and "limite diário" in transport.texts[-1]
