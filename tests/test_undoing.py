"""Undoing a conferência (#79): the lançamentos, the figures and what is expected are as before it, but for what a person changed since.
Over HTTP, with a scripted model. What a conferência does: test_conferencias.py, test_correcting.py and test_asking.py."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from nheww import categories, exclusion, removing, undoing
from nheww.db import Database
from nheww.models import Device
from tests.helpers import (
    FakeLLM,
    answers,
    excluded,
    is_doubt,
    is_entry,
    is_new,
    mechanical,
    rows_with,
    say,
    use,
)
from tests.over_http import ana, bruno, casa, with_people  # noqa: F401 - fixtures
from tests.phones import Casa
from tests.test_asking import asked, code, message, pix, rent, tap  # noqa: F401
from tests.test_conferencias import (
    CHEMIST,
    LUNCH,
    Killed,
    begin,
    conta,
    give,
    item,
    items,
    page,
    tell,
)
from tests.test_correcting import (
    came,
    count,
    entry,
    figures,
    form,
    lunch_of,
    numbers,
    says,
    seen_as,
)
from tests.test_cotas import created
from tests.test_files import send
from tests.test_fixos import RENT, make
from tests.test_reading import (
    COLUMNS,
    EXTRATO,
    LINES,
    ONE_COLUMN,
    READ,
    UNNUMBERED,
    registered,
    sent,
    there,
)

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

SHOP = ("08", "-70.00", "Compra no débito - LOJA LUA", "a5")
KNOWN = {
    "FARMACIA_BOA_HORA": lambda m: is_new(m, "Farmácia Boa Hora", "Saúde"),
    "LOJA_LUA": lambda m: is_new(m, "Loja Lua", "Casa"),
}


async def undo(phone, seen: dict, status: int = 200) -> dict:
    answer = await phone.post(f"/api/conferencias/{seen['conferencia']['id']}/undo")
    assert answer.status_code == status, answer.text
    return answer.json()


async def change(casa, phone, number: int, **fields) -> None:
    revision = (await casa.store.marks([number]))[number]["revision"]
    answer = await phone.patch(f"/api/entries/{number}", json={"revision": revision} | fields)
    assert answer.status_code == 200, answer.text


async def ledger(casa, phone) -> dict:
    """All that a conferência may touch, and the figures that people see: by month, categoria, person, method, and by conta."""
    rows = {
        table: [
            {name: row[name] for name in row.keys() if name not in ("updated_at", "former", "shown")}  # noqa: SIM118 - a Row
            for row in casa.db.rows(f"SELECT * FROM {table}")
        ]
        for table in ("transactions", "transaction_categories", "purchases", "previstos", "counterparties")
    }
    by_conta = casa.db.rows("SELECT left_account, reached_account, kind, sum(amount) AS all_of_it FROM ledger GROUP BY 1, 2, 3 ORDER BY 1, 2, 3")
    painel = [
        await figures(phone, month) | {"ledger": 0}
        for month in ("2026-10", "2026-11", "2026-12", "2027-01")
    ]
    return {**rows, "contas": [tuple(row) for row in by_conta], "painel": painel}


def told_of(seen: dict) -> dict:
    return {name: seen["undoing"][name] for name in ("back", "out", "changed", "elsewhere")}


NOTHING = {"back": 0, "out": 0, "changed": 0, "elsewhere": 0}


# --- as it was ----------------------------------------------------------------------------------------------------


async def test_everything_is_as_it_was(casa, ana, bruno):
    """An amount, a day with its hour, a conta that was filled in, one that was added, and one that waited."""
    await conta(ana, name="Outra", number="99999-1", kind="savings")
    await conta(ana)
    lunch = await tell(casa, filled=True)
    await created(ana, "900", "Restaurantes", "Casa", "Saúde")
    late = await tell(casa, day="2026-10-31", amount="70", party="Loja Lua", category="Casa")
    await change(casa, ana, late, time="21:40")
    before = await ledger(casa, ana)
    assert before["painel"][2]["cotas"]  # that began in December
    casa.llm.settles = [says(
        FARMACIA_BOA_HORA=KNOWN["FARMACIA_BOA_HORA"], RONALDA_SOUZA=lambda m: is_doubt(m, "what_for", counterparty="Ronalda"),
        SABOR_MINEIRO=lambda m: is_entry(m, lunch), LOJA_LUA=lambda m: is_entry(m, late),
    )]  # fmt: skip
    shop = ("04", "-71.10", SHOP[2], "a5")
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST, shop, pix("09"), first="20261025"))
    assert came(seen) == ["corrected", "corrected", "added", "waits"]
    assert told_of(seen) == NOTHING | {"back": 2, "out": 1} and seen["undoing"]["until"] is None  # it is still open
    assert (await ledger(casa, ana))["painel"] != before["painel"]

    now = await undo(bruno, seen)
    assert (now["step"], now["undone_by"], now["ended_by"], now["asks"], now["waits"]) == ("finished", "Bruno", None, None, 0)
    assert await ledger(casa, ana) == before
    seen = await page(ana, seen_as(seen))
    assert came(seen) == ["undone"] * 4 and seen["questions"] == [] and numbers(seen) == [None] * 4
    assert (seen["undoing"], seen["stayed"], seen["undone_on"]) == (None, [], "2026-12-01")
    assert (await item(ana))["text"].endswith("4 movimentações. Desfeita por Bruno.")
    history = (await entry(ana, lunch))["history"]
    assert [one["done"] for one in history] == ["registrado", "conferido", "desfeito"]
    assert (history[-1]["person"], history[-1]["conferencia"]) == ("Bruno", seen["conferencia"]["id"])
    assert {"what": "Valor", "before": "R$ 45,90", "after": "R$ 45,00"} in history[-1]["changes"]


async def test_the_way_it_was_told_as_paid(casa, ana):
    """Somebody said "É o mesmo" of a lunch on the cartão: it became a purchase on the conta."""
    await conta(ana)
    lunch = await tell(casa, method="credit_card")
    before = await ledger(casa, ana)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_doubt(m, "which", may_be=[lunch], counterparty="Sabor Mineiro"))]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90")))
    await tap(ana, seen["questions"][0], f"same:{lunch}")
    assert (await entry(ana, lunch))["method_code"] == "debit_card"
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_one_parcela_and_its_purchase(casa, ana):
    await conta(ana)
    known = {"kind": "expense", "description": "Curso", "counterparty": "Escola Lua", "method": "boleto", "currency": "BRL", "user_id": 1, "created_by": 1}
    category = casa.store.find_category("Restaurantes")["id"]
    first = (await casa.store.insert_transaction(**known, amount="300", occurred_on=date(2026, 11, 5), installments=3, category_ids=[category]))["id"]
    before = await ledger(casa, ana)
    casa.llm.settles = [says(ESCOLA_LUA=lambda m: is_entry(m, first))]
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-101.50", "Pagamento de boleto - ESCOLA LUA", "b1")))
    assert told_of(seen) == NOTHING | {"back": 1}
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_parcelas_that_were_added_together_go_or_stay_together(casa, ana):
    """No extrato of a conta adds a purchase in parcelas yet, but the form can."""
    seen = await asked(casa, ana, pix("05"))
    before = await ledger(casa, ana)
    made = await casa.store.insert_transaction(kind="expense", amount="800", currency="BRL", occurred_on=date(2026, 11, 5), installments=8, description="Geladeira", category_ids=[casa.store.find_category("Casa")["id"]], counterparty="Loja Lua", method="boleto", user_id=1, conferencia=1)
    seen = await page(ana, seen_as(seen))
    assert told_of(seen) == NOTHING | {"out": 1}  # one purchase
    await change(casa, ana, made["id"] + 3, description="Geladeira nova")
    seen = await page(ana, seen_as(seen))
    assert told_of(seen) == NOTHING | {"changed": 1}
    await change(casa, ana, made["id"] + 3, description="Geladeira")
    casa.db.run("DELETE FROM entry_changes WHERE done = 'atualizado'")
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_a_previsto_that_an_answer_confirmed_waits_again(casa, rent):
    ana, seen = rent
    before = await ledger(casa, ana)
    await tap(ana, seen["questions"][0], seen["questions"][0]["answers"][0]["code"])
    assert count(casa) == 1
    await undo(ana, seen)
    after = await ledger(casa, ana)
    assert after["painel"] == before["painel"] and after["transactions"] == []
    assert casa.db.value("SELECT count(*) FROM previstos WHERE transaction_id IS NOT NULL OR settled_by IS NOT NULL") == 0


async def test_the_line_of_that_previsto_too(casa, ana):
    casa.now = datetime(2026, 11, 3, 15, tzinfo=UTC)
    ana = await casa.logged_in("Ana")
    await conta(ana)
    await make(ana, RENT, month="2026-11")
    casa.now = datetime(2026, 11, 6, 15, tzinfo=UTC)
    await casa.tick()
    ana = await casa.logged_in("Ana")
    [line] = [one for one in await items(ana) if one["previsto"]]
    before = await ledger(casa, ana)
    casa.llm.settles = [says(IMOBILIARIA_SOL=lambda m: is_new(m, "Imobiliária Sol", "Casa"))]
    seen = await begin(casa, ana, await give(casa, ana, ("05", "-2650.00", "Pix enviado - IMOBILIARIA SOL", "r")))
    await tap(ana, seen["questions"][0], seen["questions"][0]["answers"][0]["code"])
    [there] = [one for one in await items(ana) if one["id"] == line["id"]]
    assert there["entry"] and not there["previsto"]
    await undo(ana, seen)
    [there] = [one for one in await items(ana) if one["id"] == line["id"]]
    assert there | {"changed": 0} == line | {"changed": 0}
    assert await ledger(casa, ana) == before


async def test_a_line_that_showed_one_that_is_gone_says_so(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(**KNOWN)]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    place = await casa.store.add_message(kind="entry", transaction_id=1, done="a excluir", user_id=1)
    await undo(ana, seen)
    assert next(one for one in await items(ana) if one["id"] == place)["text"] == undoing.GONE.entry


async def test_a_pending_lancamento_of_the_conversa_that_became_one(casa, ana):
    await conta(ana)
    casa.llm.queue(use(("ask_question", {"question": "Quem recebeu?", "options": [], "entry": {"kind": "expense", "amount": 45, "description": "Almoço", "date": "2026-11-05"}})))
    await message(casa, ana, "45 de almoço dia 5", "m")
    before = await ledger(casa, ana)
    seen = await begin(casa, ana, await give(casa, ana, LUNCH))
    pending = casa.db.rows("SELECT id, status FROM pending_entries WHERE message_id IS NOT NULL")
    await undo(ana, seen)
    assert casa.db.rows("SELECT id, status FROM pending_entries WHERE message_id IS NOT NULL") == pending
    assert await ledger(casa, ana) == before


# --- what a person changed ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("what", [{"amount": "50,00"}, {"category": "Mercado"}, {"description": "Almoço com a Bia"}, {"date": "2026-11-04"}])
async def test_what_a_person_corrected_since_stays_and_is_named(casa, ana, what):
    await conta(ana)
    lunch = await tell(casa)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch), **KNOWN)]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST, SHOP))
    chemist = numbers(seen)[1]
    for number in (lunch, chemist):
        await change(casa, ana, number, **what)
    as_they_are = [await entry(ana, number) for number in (lunch, chemist)]
    seen = await page(ana, seen_as(seen))
    assert told_of(seen) == NOTHING | {"out": 1, "changed": 2}
    await undo(ana, seen)
    seen = await page(ana, seen_as(seen))
    assert sorted((one["entry"]["number"], one["why"]) for one in seen["stayed"]) == [(lunch, "changed"), (chemist, "changed")]
    for was in as_they_are:
        now = await entry(ana, was["entry"]["number"])
        ignored = {"entry": was["entry"] | {"revision": 0}, "history": 0, "bank": 0}
        assert now | ignored == was | ignored and now["entry"] | {"revision": 0} == was["entry"] | {"revision": 0}
        assert (now["history"][-1]["done"], now["history"][-1]["person"], now["bank"]) == ("mantido", "Ana", None)
    assert count(casa) == 2


async def test_also_when_nheww_was_asked_to(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(**KNOWN)]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    casa.llm.queue(use(("update_transaction", {"transaction_id": 1, "notes": "da Bia"})), say("Anotei, Ana."))
    await message(casa, ana, "o remédio era da Bia", "m")
    assert (await entry(ana, 1))["notes"] == "da Bia"
    assert told_of(await page(ana, seen_as(seen))) == NOTHING | {"changed": 1}


async def test_what_was_corrected_before_the_conferencia_is_no_reason(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    await change(casa, ana, lunch, amount="46,00")
    before = await ledger(casa, ana)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch))]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90")))
    await undo(ana, seen)
    assert await ledger(casa, ana) == before


async def test_one_that_was_excluded_stays_excluded(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch), **KNOWN)]
    seen = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST))
    chemist = numbers(seen)[1]
    for number in (lunch, chemist):
        await excluded(casa.store, number)
    seen = await page(ana, seen_as(seen))
    assert told_of(seen) == NOTHING
    await undo(ana, seen)
    assert count(casa) == 0 and (await page(ana, seen_as(seen)))["stayed"] == []
    for number, amount in ((lunch, "45,00"), (chemist, "32,90")):
        back = await ana.post(f"/api/entries/{number}/restore")
        assert back.status_code == 200 and back.json()["entry"]["amount"] == amount


async def test_one_that_was_excluded_and_brought_back_is_as_if_nothing_had_happened(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(**KNOWN)]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    await excluded(casa.store, 1)
    await ana.post("/api/entries/1/restore")
    await undo(ana, seen)
    assert count(casa) == 0


# --- another conferência that has it too ----------------------------------------------------------------------------


async def two(casa, ana) -> tuple[dict, dict, int]:
    """A lunch that the first corrects, a chemist that it adds, and an extrato after it that has both, and a shop."""
    await conta(ana)
    lunch = await tell(casa)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, lunch), **KNOWN)]
    first = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST))
    casa.llm.settles = [says(**KNOWN)]
    second = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST, SHOP, key="2"))
    assert came(second) == ["right", "right", "added"]
    return first, second, lunch


async def test_undoing_the_earlier_one_leaves_the_later_one_right(casa, ana):
    first, second, lunch = await two(casa, ana)
    figures = (await ledger(casa, ana))["painel"]
    first = await page(ana, seen_as(first))
    assert told_of(first) == NOTHING | {"elsewhere": 2}
    await undo(ana, first)
    assert (await ledger(casa, ana))["painel"] == figures
    first, second = await page(ana, seen_as(first)), await page(ana, seen_as(second))
    assert [one["why"] for one in first["stayed"]] == ["elsewhere"] * 2
    assert came(second) == ["corrected", "added", "added"]  # what was done is what this one does now
    assert second["movimentos"][0]["was"] == {"amount": "45,00", "date": None, "kind": None}
    assert told_of(second) == NOTHING | {"back": 1, "out": 2}
    await undo(ana, second)
    assert count(casa) == 1 and (await entry(ana, lunch))["entry"]["amount"] == "45,00" and (await entry(ana, lunch))["conta"] is None


async def test_undoing_the_later_one_leaves_the_earlier_one_right(casa, ana):
    first, second, lunch = await two(casa, ana)
    assert told_of(second) == NOTHING | {"out": 1}
    await undo(ana, second)
    first = await page(ana, seen_as(first))
    assert came(first) == ["corrected", "added"] and numbers(first)[0] == lunch and count(casa) == 2
    await undo(ana, first)
    assert count(casa) == 1 and (await entry(ana, lunch))["entry"]["amount"] == "45,00"


async def test_of_three_the_next_one_takes_it_over(casa, ana):
    first, second, lunch = await two(casa, ana)
    third = await begin(casa, ana, await give(casa, ana, lunch_of("45.90"), CHEMIST, SHOP, key="3"))
    await undo(ana, first)
    await undo(ana, second)
    third = await page(ana, seen_as(third))
    assert came(third) == ["corrected", "added", "added"] and count(casa) == 3
    await undo(ana, third)
    assert count(casa) == 1 and (await entry(ana, lunch))["entry"]["amount"] == "45,00"


async def test_a_question_that_the_later_one_took_over_is_asked_by_the_earlier_one_again(casa, ana):
    first = await asked(casa, ana, pix("05"), pix("12"))
    question = first["questions"][0]["said"]
    await ana.post(f"/api/conferencias/{first['conferencia']['id']}/end")
    before = await ledger(casa, ana)
    second = await asked(casa, ana, pix("05"), pix("12"), key="2")
    assert (await page(ana, seen_as(first)))["questions"] == []
    await tap(ana, second["questions"][0], code(second["questions"][0], "Casa"))
    assert came(await page(ana, seen_as(first))) == ["added", "added"] and count(casa) == 2
    assert told_of(await page(ana, seen_as(second))) == NOTHING | {"out": 2}
    await undo(ana, second)
    first = await page(ana, seen_as(first))
    assert came(first) == ["waits", "waits"] and [one["said"] for one in first["questions"]] == [question]
    assert await ledger(casa, ana) == before
    await tap(ana, first["questions"][0], code(first["questions"][0], "Casa"))
    assert count(casa) == 2


async def test_and_when_the_earlier_one_goes_the_later_one_still_asks(casa, ana):
    first = await asked(casa, ana, pix("05"))
    old = first["questions"][0]
    await ana.post(f"/api/conferencias/{first['conferencia']['id']}/end")
    second = await asked(casa, ana, pix("05"), key="2")
    await undo(ana, first)
    second = await page(ana, seen_as(second))
    assert len(second["questions"]) == 1
    await tap(ana, old, code(old, "Casa"))  # a page that was open meanwhile
    assert came(await page(ana, seen_as(second))) == ["added"]


async def test_the_other_side_of_a_transferencia(casa, ana):
    here, savings = await conta(ana), await conta(ana, name="Poupança", number="99999-1", kind="savings")
    moved = await tell(casa, amount="44", kind="transfer", category=None, method="pix", conta=here, to_conta=savings)
    casa.llm.settles = [says(SABOR_MINEIRO=lambda m: is_entry(m, moved))]
    first = await begin(casa, ana, await give(casa, ana, LUNCH))
    second = await begin(casa, ana, await give(casa, ana, ("05", "45.00", "Aplicação"), number="99999-1", key="2"))
    assert (came(first), came(second)) == (["corrected"], ["right"])
    await undo(ana, first)
    assert came(await page(ana, seen_as(second))) == ["right"] and (await entry(ana, moved))["entry"]["amount"] == "45,00"
    await undo(ana, second)
    assert (await entry(ana, moved))["entry"]["amount"] == "44,00"


# --- it is forgotten, and can be sent again ---------------------------------------------------------------------------


async def test_what_was_learned_is_forgotten_and_the_same_extrato_begins_from_the_start(casa, ana):
    rows = (*(pix(day) for day in ("05", "12")), CHEMIST)
    casa.llm.settles = []
    seen = await asked(casa, ana, *rows)
    first = [one["said"] for one in seen["questions"]]
    for question in seen["questions"]:
        await tap(ana, question, code(question, "Casa") if "Ronalda" in question["said"] else "leave")
    assert came(await page(ana, seen_as(seen))) == ["added", "out", "added"]
    await undo(ana, seen)
    thought = len(casa.llm.settled)
    again = await asked(casa, ana, *rows, key="2")
    assert [one["said"] for one in again["questions"]] == first and len(casa.llm.settled) > thought
    assert again["conferencia"]["id"] != seen["conferencia"]["id"] and count(casa) == 0


# --- while it runs --------------------------------------------------------------------------------------------------------


async def test_undone_while_the_model_thinks_nothing_is_written_and_the_next_one_does_not_wait(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    before = await ledger(casa, ana)
    given = await give(casa, ana, LUNCH, CHEMIST)
    thinks = asyncio.Event()

    async def forever(there):
        thinks.set()
        await asyncio.Event().wait()

    casa.llm.settles = [forever, says(**KNOWN)]
    await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")
    await thinks.wait()
    assert (await page(ana, given))["conferencia"]["step"] == "comparing"
    await undo(ana, given)
    await casa.engine.idle()
    assert await ledger(casa, ana) == before and (await entry(ana, lunch))["conta"] is None
    assert casa.db.value("SELECT count(*) FROM pending_entries") + casa.db.value("SELECT count(*) FROM conciliacoes") == 0
    assert came(await begin(casa, ana, await give(casa, ana, LUNCH, CHEMIST, key="2"))) == ["right", "added"]


async def test_undone_while_an_answer_in_words_is_read(casa, ana, bruno, monkeypatch):
    seen = await asked(casa, ana, pix("05"))
    casa.llm.answers = [answers(result="new", kind="expense", category="Casa", description="Faxina")]
    reads = casa.llm.chat

    async def slowly(*args, **more):
        await undo(bruno, seen)
        return await reads(*args, **more)

    monkeypatch.setattr(casa.llm, "chat", slowly)
    answer = await ana.post(f"/api/conferencias/doubts/{seen['questions'][0]['id']}/write", json={"text": "foi a faxina"})
    assert answer.status_code == 404, answer.text
    assert len(casa.llm.answered) == 1 and count(casa) == 0


async def test_the_form_that_was_open_meanwhile_adds_nothing(casa, ana):
    seen = await asked(casa, ana, pix("05"))
    await undo(ana, seen)
    answer = await ana.post("/api/entries", json=form(seen["movimentos"][0]["doubt"]))
    assert answer.status_code == 404 and count(casa) == 0


async def test_one_that_did_not_begin(casa, ana):
    await conta(ana)
    given = await give(casa, ana, LUNCH)
    assert (await page(ana, given))["undoing"] is None
    assert (await undo(ana, given))["undone_by"] == "Ana"


async def test_undone_while_its_file_is_read_nothing_of_it_is_written(casa, ana):
    """Its page offers "Descartar" then, but an undoing may still come in."""
    await registered(ana, casa)
    reads, goes_on = asyncio.Event(), asyncio.Event()

    async def slow(there):
        reads.set()
        await goes_on.wait()
        return mechanical(there)

    casa.llm.lines = [slow]
    await send(ana, "\n".join(LINES).encode(), name="extrato.txt")
    await asyncio.wait_for(reads.wait(), 5)
    given = await item(ana)
    assert given["conferencia"]["readings"] and rows_with(casa.db, "COMPRA SABOR MINEIRO")
    await undo(ana, given)
    goes_on.set()
    await casa.engine.idle()
    now = await item(ana)
    assert (now["conferencia"]["undone_by"], now["conferencia"]["readings"], now["conferencia"]["extratos"]) == ("Ana", [], [])
    assert now["text"] == "Conferência de extratos: Desfeita por Ana."
    assert rows_with(casa.db, "COMPRA SABOR MINEIRO") == [] and (await page(ana, now))["movimentos"] == []
    casa.llm.recognised = [EXTRATO]
    again = await sent(casa, ana, "\n".join(LINES), key="2", name="extrato.txt")
    assert await there(ana, again) == READ


async def test_undone_while_nheww_asks_whose_the_file_is(casa, ana):
    await registered(ana, casa, {"is": "extrato", "contas": []})
    await conta(ana, name="Outra", number="999-1")
    casa.llm.recognised, casa.llm.columns = [{"is": "extrato", "contas": [1, 2]}], [COLUMNS]
    given = await sent(casa, ana, UNNUMBERED)
    [reading] = given["conferencia"]["readings"]
    assert reading["asks"] == "conta"
    await undo(ana, given)
    late = await ana.post(f"/api/conferencias/files/{reading['id']}/conta", json={"answer": 1})
    assert late.status_code == 404, late.text
    assert casa.db.value("SELECT count(*) FROM movimentos") == 0


async def test_what_was_asked_to_be_left_out_is_so_no_more(casa, ana):
    await registered(ana, casa, EXTRATO | {"leaves_out": True})
    casa.llm.columns, casa.llm.leaves = [COLUMNS], ["1"]
    seen = await begin(casa, ana, await sent(casa, ana, ONE_COLUMN, text="ignora as compras do Sabor Mineiro"))
    assert [one["left_out"] for one in seen["movimentos"]] == [True, False]
    await undo(ana, seen)
    assert [one["left_out"] for one in (await page(ana, seen))["movimentos"]] == [False, False]
    casa.llm.recognised, casa.llm.columns = [EXTRATO], [COLUMNS]
    again = await sent(casa, ana, ONE_COLUMN, key="2")
    assert came(await page(ana, again)) == ["waits", "waits"]
    assert came(await begin(casa, ana, again)) == ["waits", "waits"]


# --- who, and until when -----------------------------------------------------------------------------------------------------


async def test_two_who_undo_at_once(casa, ana, bruno):
    await conta(ana)
    casa.llm.settles = [says(**KNOWN)]
    lunch = await tell(casa)
    seen = await begin(casa, ana, await give(casa, ana, LUNCH, CHEMIST))
    both = await asyncio.gather(undo(ana, seen), undo(bruno, seen))
    assert both[0] == both[1] and count(casa) == 1
    assert [one["done"] for one in (await entry(ana, lunch))["history"]].count("desfeito") == 1


async def test_for_thirty_days_after_it_ended(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(**KNOWN)]
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST))
    assert seen["undoing"]["until"] == "2026-12-31"
    casa.now += timedelta(days=30)
    ana = await casa.logged_in("Ana")
    assert (await page(ana, seen_as(seen)))["undoing"]
    casa.now += timedelta(days=1)
    ana = await casa.logged_in("Ana")
    late = await page(ana, seen_as(seen))
    assert late["undoing"] is None and came(late) == ["added"]
    assert "30 dias" in (await undo(ana, seen, 409))["error"] and count(casa) == 1


async def test_nobody_is_notified_of_it(casa, ana):
    await conta(ana)
    casa.llm.settles = [says(**KNOWN)]
    _, browser = await casa.notified_phone("Bruno")
    seen = await begin(casa, ana, await give(casa, ana, CHEMIST, pix("09")))
    await casa.notify()
    browser.got.clear()
    await undo(ana, seen)
    await casa.notify()
    casa.now += timedelta(days=1)
    await casa.tick()
    assert browser.told == []


def test_nothing_that_runs_the_model_knows_how_to_undo():
    source = Path(undoing.__file__).parent
    knows = {str(file.relative_to(source)) for file in source.rglob("*.py") if re.search(r"^\s*(from|import) .*\bundoing\b", file.read_text(), re.M)}
    assert knows == {"web/conferencias.py"}


# --- what a later change of the ledger does to what was kept ----------------------------------------------------------------


async def test_a_categoria_that_was_merged_or_is_gone_since(casa, ana):
    """A gasto that became a transferência has none, and undoing looks where its own went."""
    lunch = await tell(casa)
    other = await tell(casa, party="Loja Lua", category="Mercado")
    for number in (lunch, other):
        await casa.store.update_transaction(number, {"kind": "transfer", "categories": []}, conferencia=await opened(casa, ana))
    restaurantes, mercado, casa_ = (casa.store.find_category(name)["id"] for name in ("Restaurantes", "Mercado", "Casa"))
    device = Device(1, await casa.store.person(1), "Chrome no Android", casa.now, casa.now)
    categories.merge(casa.store, restaurantes, casa_, device, 0)
    # It is told that this one would be a gasto again, with nothing (#95).
    needed = removing.of_each(casa.db)[mercado]
    assert needed == removing.Leaving(need=removing.Held(entries=1))
    with pytest.raises(categories.NeedsAnother):
        categories.remove(casa.store, mercado, device, needed)
    categories.remove(casa.store, mercado, device, needed, casa_)
    await undo(ana, await item(ana))
    rows = [(entry["kind"], entry["categories"]) for entry in reversed(casa.store.entries([lunch, other]))]
    assert rows == [("expense", ["Casa"]), ("expense", ["Casa"])]


async def opened(casa, phone) -> int:
    if (given := await item(phone)) is None:
        await conta(phone)
        given = await give(casa, phone, CHEMIST)
    return given["conferencia"]["id"]


async def test_a_parcela_that_is_erased_leaves_nothing_in_what_was_kept(casa, ana):
    made = await casa.store.insert_transaction(kind="expense", amount="300", currency="BRL", occurred_on=date(2026, 11, 5), installments=3, description="Curso", category_ids=[casa.store.find_category("Casa")["id"]], counterparty="Escola Lua", method="boleto", user_id=1)
    await casa.store.update_transaction(made["id"], {"notes": "zebra"}, whole=True, conferencia=await opened(casa, ana))
    await casa.store.update_transaction(made["id"], {"notes": None}, whole=True, by=1)
    touched = "SELECT touched FROM entry_changes WHERE touched IS NOT NULL"
    assert len(casa.db.value(touched)) == 3
    await excluded(casa.store, made["id"])
    exclusion.erase_final(casa.store, datetime(2027, 6, 1, tzinfo=UTC))
    assert [one["id"] for one in casa.db.value(touched)] == [made["id"] + 1, made["id"] + 2]


# --- a stop -------------------------------------------------------------------------------------------------------------------


async def test_stopped_anywhere_the_conferencia_is_whole_or_undone(monkeypatch, tmp_path):
    casa = Casa(tmp_path / "nheww.db")
    casa.llm = FakeLLM()
    await with_people(casa)
    ana = await casa.logged_in("Ana")
    first, _, _ = await two(casa, ana)
    await change(casa, ana, 1, description="Almoço com a Bia")
    before = await ledger(casa, ana)
    real, left = {name: getattr(Database, name) for name in ("rows", "run")}, [0]

    def frail(original):
        def statement(self, sql, *args):
            left[0] -= 1
            if left[0] < 0:
                raise Killed
            return original(self, sql, *args)

        return statement

    device = await casa.store.device(casa.db.value("SELECT token FROM devices"))
    at, died = 0, True
    while died:
        died, left[0] = False, at
        with monkeypatch.context() as patch:
            for name, original in real.items():
                patch.setattr(Database, name, frail(original))
            try:
                undoing.undo(casa.store, first["conferencia"]["id"], device)
            except Killed:
                died = True
        await casa.engine.idle()
        if died:
            assert await ledger(casa, ana) == before, f"stopped at statement {at}"
            whole = await page(ana, seen_as(first))
            assert came(whole) == ["corrected", "added"] and whole["conferencia"]["undone_by"] is None
        at += 1
    assert at > 20 and (await page(ana, seen_as(first)))["conferencia"]["undone_by"] == "Ana"
    await casa.stop()
