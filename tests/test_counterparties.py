"""The other side of an entry: the shop, company or person that was paid, or that paid.

Every entry has one: when the message does not say who it was and nothing points at one, nheww
asks before recording. It is one row, under one name, however it is written the next time; and
what the earlier entries with a counterparty were (which kind, in which category) is shown to
the model with every run, as the hint for filing the next one: "Ronalda" has always been the
diarista, "iFood" has always been food. Nobody configures that: it is counted from the ledger.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

import pytest

from nheww.models import Attachment, Inbound, User
from nheww.prompts import SYSTEM_PROMPT, build_context, said_by_people
from nheww.store import StoreError
from nheww.tools import RunState, Toolbox
from tests.helpers import ANA, say, use, waiting

HEADING = "# Known counterparties (name | entries so far | what they were: kind in category, with how many)"


async def entry(store, counterparty: str | None, category: str | None = "Restaurantes", *, kind="expense", day=1, **extra) -> dict:
    category_id = (await store.resolve_category(category, None))[0] if category else None
    return await store.insert_transaction(
        kind=kind, amount=Decimal("10.00"), currency="BRL", description="Lançamento", method="pix",
        occurred_at=dt.datetime(2026, 11, day, 12, 40, tzinfo=store.tz),
        category_id=category_id, counterparty=counterparty, **extra,
    )


def text(message_id: int, body: str, **extra) -> Inbound:
    return Inbound(chat_id=ANA.telegram_id, sender=ANA, message_id=message_id, text=body, **extra)


def known(context: str) -> list[str]:
    """The lines of the "Known counterparties" section of a context."""
    return context.split(HEADING + "\n")[1].split("\n\n")[0].splitlines()


# ---- one row, one name -----------------------------------------------------------------------


async def test_a_counterparty_has_one_name_however_it_is_written(store, db):
    first = await entry(store, "iFood")
    again = await entry(store, "  IFOOD ", day=2)
    accented = await entry(store, "Açougue do Zé", "Mercado", day=3)
    plain = await entry(store, "acougue  do ze", "Mercado", day=4)
    # The first spelling is the name; the later ones are the same counterparty.
    assert [t["counterparty"] for t in (first, again, accented, plain)] == ["iFood", "iFood", "Açougue do Zé", "Açougue do Zé"]
    assert [tuple(r) for r in await db.fetch("SELECT id, name, slug FROM counterparties ORDER BY id")] == [
        (1, "iFood", "ifood"), (2, "Açougue do Zé", "acougue do ze"),
    ]
    assert [r["counterparty_id"] for r in await db.fetch("SELECT counterparty_id FROM transactions ORDER BY id")] == [1, 1, 2, 2]
    # It is searched as it is kept, and the view the model queries shows the name.
    assert len(await store.find_transactions(text="ifood")) == 2 and len(await store.find_transactions(text="açougue")) == 2
    assert [tuple(r) for r in await db.fetch("SELECT counterparty, count(*) FROM ledger GROUP BY 1 ORDER BY 1")] == [
        ("Açougue do Zé", 2), ("iFood", 2),
    ]


async def test_there_is_no_entry_without_a_counterparty(store, db):
    for nobody in (None, "", "   "):
        with pytest.raises(StoreError, match="An entry needs a counterparty"):
            await entry(store, nobody)
    # Nothing was kept of the attempts: no entry, and nobody invented to fill the place.
    assert await db.fetchval("SELECT count(*) FROM transactions") == 0
    assert await db.fetchval("SELECT count(*) FROM counterparties") == 0
    assert await store.counterparty_habits() == []


async def test_the_counterparty_of_an_entry_is_changed_and_never_removed(store, db):
    tx = await entry(store, "Drogasil", "Saúde")
    other = await entry(store, "Pague Menos", "Saúde", day=2)

    # To a counterparty that exists, written differently: the same row, its own spelling.
    moved = await store.update_transaction(tx["id"], {"counterparty": "pague menos"})
    assert moved["counterparty"] == "Pague Menos" and await db.fetchval("SELECT count(*) FROM counterparties") == 2
    assert await db.fetchval("SELECT search FROM transactions WHERE id = ?1", tx["id"]) == "lancamento pague menos"
    # To one that does not exist yet: it is created.
    assert (await store.update_transaction(tx["id"], {"counterparty": "Farmácia Popular"}))["counterparty"] == "Farmácia Popular"
    # A change of something else leaves it where it is, in the entry and in what is searched.
    kept = await store.update_transaction(tx["id"], {"notes": "remédio da mãe"})
    assert kept["counterparty"] == "Farmácia Popular"
    assert await db.fetchval("SELECT search FROM transactions WHERE id = ?1", tx["id"]) == "lancamento farmacia popular remedio da mae"
    # It cannot be taken away: the entry stays as it was, with everything else asked with it.
    for nobody in (None, "", "  "):
        with pytest.raises(StoreError, match="cannot be left without a counterparty"):
            await store.update_transaction(tx["id"], {"counterparty": nobody, "notes": "outra coisa"})
    kept = await store.get_transaction(tx["id"])
    assert (kept["counterparty"], kept["notes"]) == ("Farmácia Popular", "remédio da mãe")
    assert len(await store.find_transactions(text="popular")) == 1
    assert (await store.get_transaction(other["id"]))["counterparty"] == "Pague Menos"


# ---- what a counterparty has been ------------------------------------------------------------


async def test_the_history_of_a_counterparty_is_its_entries_by_kind_and_category(store):
    for day in (1, 8, 15):
        await entry(store, "Ronalda", "Diarista", day=day)
    await entry(store, "Empresa X", "Salário", kind="income", day=5)
    for day, category in ((2, "Restaurantes"), (9, "Mercado"), (16, "Restaurantes")):
        await entry(store, "iFood", category, day=day)

    # The most used first (among equals, the one used last), each with what its entries were.
    assert await store.counterparty_habits() == [
        {"name": "iFood", "entries": 3, "uses": [
            {"kind": "expense", "category": "Restaurantes", "entries": 2},
            {"kind": "expense", "category": "Mercado", "entries": 1},
        ]},
        {"name": "Ronalda", "entries": 3, "uses": [{"kind": "expense", "category": "Diarista", "entries": 3}]},
        {"name": "Empresa X", "entries": 1, "uses": [{"kind": "income", "category": "Salário", "entries": 1}]},
    ]


async def test_deleted_entries_are_not_part_of_the_history(store):
    kept = await entry(store, "iFood", "Restaurantes")
    wrong = await entry(store, "iFood", "Mercado", day=2)
    only = await entry(store, "Ronalda", "Diarista", day=3)
    await store.set_transaction_status(wrong["id"], "void")
    await store.set_transaction_status(only["id"], "void")
    # iFood is what its remaining entry was; Ronalda, with no entry left, is not listed at all,
    # not even when the message names her.
    assert await store.counterparty_habits("paguei a Ronalda") == [
        {"name": "iFood", "entries": 1, "uses": [{"kind": "expense", "category": "Restaurantes", "entries": 1}]},
    ]
    # A restored entry counts again, and so does a correction of the category.
    await store.set_transaction_status(only["id"], "confirmed")
    category = (await store.resolve_category("Delivery", None))[0]
    await store.update_transaction(kept["id"], {"category_id": category})
    assert [(h["name"], h["uses"][0]["category"]) for h in await store.counterparty_habits()] == [("Ronalda", "Diarista"), ("iFood", "Delivery")]


async def test_a_counterparty_the_message_names_is_listed_however_seldom_it_was_used(store):
    for day in (1, 2, 3):
        await entry(store, "iFood", day=day)
    await entry(store, "Açougue do Zé", "Mercado", day=4)
    await entry(store, "Zé", "Serviços", day=5)

    def names(habits: list[dict]) -> list[str]:
        return [h["name"] for h in habits]

    # Only so many are listed: the most used ones.
    assert names(await store.counterparty_habits(limit=1)) == ["iFood"]
    assert names(await store.counterparty_habits()) == ["iFood", "Zé", "Açougue do Zé"]
    # Besides them, the ones named in what the person wrote or sent, whatever the spelling and
    # the punctuation around the name. "Zé" is named there as well, and may be who is meant.
    assert names(await store.counterparty_habits("Paguei 80 no ACOUGUE DO ZE hoje", limit=1)) == ["iFood", "Zé", "Açougue do Zé"]
    assert names(await store.counterparty_habits("PAID TO: açougue-do-zé, ltda.", limit=1)) == ["iFood", "Zé", "Açougue do Zé"]
    assert names(await store.counterparty_habits("o zé veio consertar a pia", limit=1)) == ["iFood", "Zé"]
    # A name is looked for as whole words: it is not found inside another word, and a longer
    # name is not found by one of its words.
    assert names(await store.counterparty_habits("comprei um bronzeador e fui ao açougue", limit=1)) == ["iFood"]
    assert names(await store.counterparty_habits("", limit=1)) == ["iFood"]
    assert names(await store.counterparty_habits("nada a ver", limit=0)) == []


def test_names_are_looked_for_in_what_people_wrote_and_sent_not_in_what_nheww_said():
    transcript = [
        {"direction": "in", "text": "paguei isso", "quoted": "✅ Pedido no iFood", "attachments": [{"extracted": "PAID TO: Padaria Pão Quente"}]},
        {"direction": "out", "text": "Foi com a Ronalda?", "quoted": None, "attachments": []},
        {"direction": "in", "text": None, "quoted": None, "attachments": [{"extracted": None}]},
    ]
    assert said_by_people(transcript) == "paguei isso ✅ Pedido no iFood PAID TO: Padaria Pão Quente"
    assert said_by_people([]) == ""


# ---- what the model is shown and told --------------------------------------------------------


def test_the_context_lists_the_known_counterparties_with_what_they_were():
    def context(counterparties: list[dict]) -> str:
        return build_context(
            now=dt.datetime(2026, 12, 2, 15, 30), currency="BRL", user=User(1, 111, 111, "active", "Ana"), users=[], categories=[],
            notes=[], transcript=[], transactions=[], counterparties=counterparties,
        )

    assert known(context([])) == ["(none yet)"]
    habits = [
        {"name": "iFood", "entries": 10, "uses": [
            {"kind": "expense", "category": "Restaurantes", "entries": 9},
            {"kind": "expense", "category": "Mercado", "entries": 1},
        ]},
        {"name": "Ronalda", "entries": 4, "uses": [{"kind": "expense", "category": "Diarista", "entries": 4}]},
        {"name": "Empresa X", "entries": 2, "uses": [{"kind": "income", "category": None, "entries": 2}]},
    ]
    assert known(context(habits)) == [
        "- iFood | 10 | expense in Restaurantes (9), expense in Mercado (1)",
        "- Ronalda | 4 | expense in Diarista (4)",
        "- Empresa X | 2 | income in (no category) (2)",
    ]
    # They come right after the categories they point at.
    assert context(habits).index("# Existing categories") < context(habits).index(HEADING) < context(habits).index("# Memory")


def test_the_model_is_told_how_to_use_a_counterparty_and_its_history():
    assert "### What a counterparty usually is" in SYSTEM_PROMPT
    # Every entry has one. It takes the known name as it is listed, and is never invented.
    assert "- counterparty: required." in SYSTEM_PROMPT and "Without a counterparty there is no entry" in SYSTEM_PROMPT
    assert "pass its name exactly as listed" in SYSTEM_PROMPT and "Never invent a shop or a person" in SYSTEM_PROMPT
    # Nobody configures what a counterparty is: the model reads it off the ledger. A consistent
    # history files the next entry without a question; the message wins over it.
    assert "Nobody configures what each counterparty is: you find it out from the ledger." in SYSTEM_PROMPT
    assert "file the new one the same way without asking" in SYSTEM_PROMPT
    assert "What the message or the receipt says wins over the history" in SYSTEM_PROMPT


def test_the_model_is_told_to_ask_before_recording_when_who_or_what_cannot_be_inferred():
    # The four things an entry cannot exist without, and what to do when one is missing.
    assert "An entry cannot exist without four things: its kind, its amount, its counterparty and its category." in SYSTEM_PROMPT
    assert "do not record yet and do not guess: ask for it with ask_question, and call nothing else" in SYSTEM_PROMPT
    assert "Record when the answer arrives" in SYSTEM_PROMPT
    assert "Never fill a missing one with a name or a category taken from the examples in these instructions" in SYSTEM_PROMPT
    # Who it was: named, or the only one the history points at, or asked.
    assert "3. Otherwise ask before recording" in SYSTEM_PROMPT
    # What it was: said, or what that counterparty has been, or asked. The old rule is gone.
    assert "If neither tells you" in SYSTEM_PROMPT and "do not guess and do not record: ask" in SYSTEM_PROMPT
    assert "Do not ask people for the category" not in SYSTEM_PROMPT
    # Everything else is still recorded first and asked after.
    assert "For everything else, record first and ask after" in SYSTEM_PROMPT
    # A question asked before recording is the whole message: nothing is said next to it.
    assert "your turn ends the moment you call ask_question: no reply is sent and the question is the whole message" in SYSTEM_PROMPT
    # Where nobody has a name (parking in the street, a street vendor), a plain one is used.
    assert "Where there is usually no name to give" in SYSTEM_PROMPT and '"Não identificado"' in SYSTEM_PROMPT


@pytest.fixture
async def toolbox(store, settings, ana):
    thread = await store.create_thread(ana.id, ana.chat_id)
    sent = dt.datetime(2026, 12, 2, 15, 30, 12, tzinfo=settings.tz)
    return Toolbox(store, settings, RunState(thread, ana, sent), [ana])


async def call(toolbox: Toolbox, name: str, **args) -> dict:
    return json.loads(await toolbox.call(name, json.dumps(args)))


async def test_the_tools_take_a_name_and_give_back_the_one_that_is_kept(toolbox, db):
    order = {"kind": "expense", "amount": 62.9, "description": "Pedido de pizza", "category": "Restaurantes"}
    first = await call(toolbox, "record_transaction", **order, date="2026-11-20", counterparty="iFood")
    again = await call(toolbox, "record_transaction", **order, date="2026-11-27", counterparty="IFOOD")
    other = await call(toolbox, "record_transaction", **order, date="2026-12-01", counterparty="Pizzaria Napoli")
    assert [r["transaction"]["counterparty"] for r in (first, again, other)] == ["iFood", "iFood", "Pizzaria Napoli"]
    assert (await call(toolbox, "query_ledger", sql="SELECT counterparty, count(*) FROM ledger GROUP BY 1 ORDER BY 1"))["rows"] == [["Pizzaria Napoli", 1], ["iFood", 2]]

    # Corrected later, when the person says who it really was: the known one, as it is kept.
    told = await call(toolbox, "update_transaction", transaction_id=3, counterparty="ifood")
    assert told["transaction"]["counterparty"] == "iFood" and await db.fetchval("SELECT count(*) FROM counterparties") == 2
    # A name is a name, not the text of a receipt.
    assert (await call(toolbox, "record_transaction", **order, date="2026-10-01", counterparty="x" * 81))["ok"] is False

    # Without one the model is told what to do instead: nothing is saved, and it has to ask.
    nobody = await call(toolbox, "record_transaction", **order, date="2026-10-02")
    assert nobody["ok"] is False and "counterparty" in nobody["error"]
    assert await db.fetchval("SELECT count(*) FROM transactions") == 3

    schema = {t["function"]["name"]: t["function"]["parameters"] for t in toolbox.schemas}
    assert "counterparty" in schema["record_transaction"]["required"]
    assert "its name exactly as listed" in schema["record_transaction"]["properties"]["counterparty"]["description"]
    assert "never removed" in schema["update_transaction"]["properties"]["counterparty"]["description"]


async def test_who_was_paid_is_asked_before_the_entry_is_recorded(engine, llm, transport, store, ana, bruno):
    # The message says what and how much, not where. An entry cannot exist without that, and
    # nothing in the ledger points at one place: nheww asks, and records nothing yet.
    where = {"question": "Onde foi o almoço de R$ 45,00, Ana?", "options": ["Sabor Mineiro", "iFood"]}
    llm.queue(use(("ask_question", where)))
    await engine.handle(text(10, "paguei 45 no almoço, no pix"))
    question, line = transport.all_to(ANA.telegram_id)
    assert question == "Onde foi o almoço de R$ 45,00, Ana?" and waiting(1).match(line)
    assert await store.find_transactions() == [] and transport.to(bruno.chat_id) == []
    # The run ended at the question: the model was not asked for anything to go with it.
    assert len(llm.requests) == 1 and llm.script == []

    # The answer is a tap on a button. The run that gets it still has the first message, so the
    # person repeats nothing; the entry is recorded then, and only then are the others told.
    lunch = {"kind": "expense", "amount": 45, "description": "Almoço no Sabor Mineiro", "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro"}
    llm.queue(use(("record_transaction", lunch)), say("✅ Registrei o almoço no Sabor Mineiro, Ana: R$ 45,00 no Pix, em Restaurantes (#1)."))
    await engine.handle(Inbound(chat_id=ANA.telegram_id, sender=ANA, button=(1, 0)))
    assert "[Ana] paguei 45 no almoço, no pix" in llm.last_context and "Sabor Mineiro" in llm.last_context
    [tx] = await store.find_transactions()
    assert (tx["counterparty"], tx["category"], tx["amount"]) == ("Sabor Mineiro", "Restaurantes", "45.00")
    assert transport.all_to(ANA.telegram_id)[-2:] == [
        "✅ Registrei o almoço no Sabor Mineiro, Ana: R$ 45,00 no Pix, em Restaurantes (#1).", "Assunto 1 resolvido.",
    ]
    assert transport.to(bruno.chat_id) == ["<b>Ana</b>\n✅ Lançamento registrado: Almoço no Sabor Mineiro"]
    assert [c["text"] for c in transport.cards if c["chat"] == bruno.chat_id] == [c["text"] for c in transport.cards if c["chat"] == ANA.telegram_id][-1:]


async def test_a_question_asked_before_recording_ends_the_run_so_nothing_is_recorded_on_a_guess(engine, llm, transport, store, db, ana, bruno):
    """Seen with the real model: after asking where the lunch was, it went on in the same run
    and recorded the lunch at a place nobody had named. The run now ends at the question."""
    where = {"question": "Onde foi o almoço de R$ 45,00, Ana?"}
    guess = {"kind": "expense", "amount": 45, "description": "Almoço no Sabor Mineiro", "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro"}
    llm.queue(use(("ask_question", where)), use(("record_transaction", guess)), say("A pergunta já foi enviada, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço, no pix"))

    # One call to the model. What it would have done next was never asked for.
    assert len(llm.requests) == 1 and len(llm.script) == 2
    assert transport.to(ANA.telegram_id) == [where["question"]]
    assert await store.find_transactions() == [] and transport.to(bruno.chat_id) == []
    # The thread waits for the answer like any other that asked something.
    assert await db.fetchval("SELECT status FROM threads") == "open"


async def test_an_answer_found_in_the_ledger_is_sent_even_when_a_question_follows_it(engine, llm, transport, store, ana):
    # A run that looked something up and found it has something to say: it does not end at the
    # question, and the answer goes out before it.
    await entry(store, "Ronalda", "Diarista")
    llm.queue(
        use(("query_ledger", {"sql": "SELECT sum(amount) FROM ledger WHERE counterparty = 'Ronalda'"})),
        use(("ask_question", {"question": "De qual mês você quer o detalhe, Ana?", "options": ["Novembro", "Dezembro"]})),
        say("Até agora foram R$ 10,00 para a Ronalda, Ana."),
    )
    await engine.handle(text(10, "quanto já pagamos pra ronalda? quero o detalhe de um mês"))
    assert len(llm.requests) == 3
    assert transport.to(ANA.telegram_id) == ["Até agora foram R$ 10,00 para a Ronalda, Ana.", "De qual mês você quer o detalhe, Ana?"]


async def test_a_question_asked_after_recording_still_gets_its_confirmation(engine, llm, transport, store, ana):
    # Record first, ask after (the payment method): the run goes on, and the model confirms.
    lunch = {"kind": "expense", "amount": 45, "description": "Almoço no Sabor Mineiro", "category": "Restaurantes", "counterparty": "Sabor Mineiro"}
    how = {"question": "Como foi pago o almoço, Ana?", "options": ["Pix", "Crédito"], "transaction_id": 1}
    llm.queue(use(("record_transaction", lunch), ("ask_question", how)), say("✅ Registrei o almoço no Sabor Mineiro, Ana: R$ 45,00, em Restaurantes (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro"))
    assert len(llm.requests) == 2
    assert transport.to(ANA.telegram_id) == ["✅ Registrei o almoço no Sabor Mineiro, Ana: R$ 45,00, em Restaurantes (#1).", how["question"]]


async def test_what_it_was_for_is_asked_when_neither_the_message_nor_the_history_says(engine, llm, transport, store, ana):
    # Somebody new, and not a word on what the payment was: the category cannot be inferred.
    what = {"question": "Esse pagamento de R$ 150,00 à Ronalda foi referente a quê, Ana?"}
    llm.queue(use(("ask_question", what)))
    await engine.handle(text(10, "pix de 150 pra Ronalda"))
    assert known(llm.last_context) == ["(none yet)"]
    assert transport.to(ANA.telegram_id) == [what["question"]] and await store.find_transactions() == []

    # The answer names what it was, in the person's words: it becomes the category.
    llm.route('{"thread": 1}')
    diarista = {"kind": "expense", "amount": 150, "description": "Diária da Ronalda", "category": "Diarista", "category_description": "faxina da casa", "method": "pix", "counterparty": "Ronalda"}
    llm.queue(use(("record_transaction", diarista)), say("✅ Registrei a diária da Ronalda: R$ 150,00 no Pix, em Diarista (#1)."))
    await engine.handle(text(11, "ela é a diarista"))
    assert [(t["counterparty"], t["category"]) for t in await store.find_transactions()] == [("Ronalda", "Diarista")]

    # From then on her history answers the question: the next run is shown it, and does not ask.
    llm.queue(use(("record_transaction", diarista | {"amount": 160})), say("✅ Anotei: R$ 160,00 à Ronalda no Pix. Mantive em Diarista, como da outra vez (#2)."))
    await engine.handle(text(12, "pix de 160 pra ronalda"))
    assert known(llm.requests[-2][1]["content"]) == ["- Ronalda | 1 | expense in Diarista (1)"]
    assert len(await store.find_transactions()) == 2 and transport.sent[-1]["buttons"] is None


async def test_every_run_is_shown_what_the_known_counterparties_have_been(engine, llm, transport, store, ana):
    ronalda = {"kind": "expense", "amount": 150, "description": "Diária da Ronalda", "category": "Diarista", "method": "pix", "counterparty": "Ronalda"}
    llm.queue(use(("record_transaction", ronalda | {"date": "2026-11-24"})), say("✅ Gasto registrado com sucesso (#1)."))
    await engine.handle(text(10, "paguei 150 pra Ronalda, a diarista, no pix"))
    assert known(llm.requests[0][1]["content"]) == ["(none yet)"]  # the household had nobody yet

    # The next time her name is enough: the run is shown what she has been so far.
    llm.queue(use(("record_transaction", ronalda | {"date": "2026-12-01", "counterparty": "ronalda"})), say("✅ Gasto registrado com sucesso (#2)."))
    await engine.handle(text(11, "paguei 150 pra ronalda"))
    assert known(llm.requests[2][1]["content"]) == ["- Ronalda | 1 | expense in Diarista (1)"]
    assert [t["counterparty"] for t in await store.find_transactions()] == ["Ronalda", "Ronalda"]

    llm.queue(say("Ronalda recebeu R$ 300,00 em 2 lançamentos."))
    await engine.handle(text(12, "quanto já pagamos pra diarista?"))
    assert known(llm.last_context) == ["- Ronalda | 2 | expense in Diarista (2)"]
    # The entries the model is shown carry the counterparty as well.
    assert '"Diária da Ronalda" · method: pix · category: Diarista · person: Ana · counterparty: Ronalda' in llm.last_context


async def test_a_seldom_used_counterparty_is_shown_when_the_message_or_the_receipt_names_it(engine, llm, transport, store, ana):
    # More counterparties than are listed, and one below them all: the bakery, used once.
    await entry(store, "Padaria Pão Quente", "Padaria")
    for n in range(40):
        for day in (2, 3):
            await entry(store, f"Loja {n:02d}", "Compras", day=day)

    llm.queue(say("Certo."))
    await engine.handle(text(10, "quanto gastamos em compras?"))
    assert len(known(llm.last_context)) == 40 and "Padaria Pão Quente" not in "\n".join(known(llm.last_context))

    llm.queue(say("Certo."))
    await engine.handle(text(11, "passei na padaria pao quente"))
    assert known(llm.last_context)[-1] == "- Padaria Pão Quente | 1 | expense in Padaria (1)" and len(known(llm.last_context)) == 41

    # A receipt is read before the run: the name on it counts as much as a typed one.
    transport.files["f1"] = b"\xff\xd8jpeg"
    llm.queue(say("Certo."))
    await engine.handle(text(12, "", attachments=[Attachment("image", "f1", "u1")]))
    assert "PAID TO: Padaria Pão Quente" in llm.last_context
    assert known(llm.last_context)[-1] == "- Padaria Pão Quente | 1 | expense in Padaria (1)"
