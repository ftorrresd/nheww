"""The card of an entry: the six fixed lines a person reads whenever an entry is recorded,
changed, restored or asked about.

    • Pago a: Sabor Mineiro          (Recebido de / Transferido para, by the kind of entry)
    • Valor: R$ 45,00
    • Data: 01/12/2026
    • Categoria: Restaurantes
    • Forma de pagamento: Pix
    • Lançamento: #31

The engine writes it, never the model: under the first paragraph of the model's reply, with the
rest of the reply below it. An entry that cannot be recorded yet is shown the same way above
the question that asks for what is missing. The other users are shown the same card, under
the name of who did it and a line saying what was done.

The transport of the tests takes the cards out of the messages (`sent`) and lists them in
`cards`; `raw` is the messages as they went out.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

from nheww.engine import MSG_EMPTY, MSG_ERROR, told
from nheww.models import Change, Inbound, OutQuestion
from nheww.prompts import SYSTEM_PROMPT
from nheww.router import Router
from nheww.text import entry_card, to_plain, with_cards
from nheww.tools import RunState, Toolbox, entry_change
from tests.helpers import ANA, BRUNO, KEY, TEST_TZ, card, say, use, waiting

LUNCH = {
    "kind": "expense", "amount": 45, "date": "2026-12-01", "description": "Almoço",
    "category": "Restaurantes", "method": "pix", "counterparty": "Sabor Mineiro",
}
D1 = "01/12/2026"  # the day of the lunch, as the card shows it
LUNCH_CARD = card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Pix", 1, date=D1)
TODAY = f"{dt.datetime.now(TEST_TZ):%d/%m/%Y}"  # the day of a message sent now
SALARY = {"kind": "income", "amount": 3200, "description": "Salário", "category": "Salário", "method": "ted", "counterparty": "Empresa X"}


def text(message_id: int, body: str, sender=ANA, **extra) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, message_id=message_id, text=body, **extra)


def tap(question_id: int, option: int, sender=ANA) -> Inbound:
    return Inbound(chat_id=sender.telegram_id, sender=sender, button=(question_id, option))


def cards(transport, chat: int = 111) -> list[str]:
    """The cards in the messages sent to one person's chat: Ana's, unless another is given."""
    return [c["text"] for c in transport.cards if c["chat"] == chat]


# ---- the card itself ---------------------------------------------------------------------------


def test_a_card_is_always_the_same_six_lines():
    entry = {"id": 31, "kind": "expense", "amount": "45.00", "currency": "BRL", "date": "2026-12-01", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix", "installments": None}
    assert entry_card(entry) == (
        "• Pago a: <b>Sabor Mineiro</b>\n"
        "• Valor: <b>R$ 45,00</b>\n"
        "• Data: <b>01/12/2026</b>\n"
        "• Categoria: <b>Restaurantes</b>\n"
        "• Forma de pagamento: <b>Pix</b>\n"
        "• Lançamento: <b>#31</b>"
    )
    assert entry_card(entry) == card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Pix", 31, date=D1)
    # The day is the one the entry happened on, as a date or as the store's text.
    assert "• Data: <b>28/02/2027</b>" in entry_card(entry | {"date": dt.date(2027, 2, 28)})
    # Without the markup it is what a terminal, or a client that refuses HTML, shows.
    assert to_plain(entry_card(entry)).splitlines()[0] == "• Pago a: Sabor Mineiro"


def test_the_first_label_says_which_way_the_money_went():
    base = {"id": 7, "amount": 100, "counterparty": "Empresa X", "category": "Salário", "method": "ted"}
    labels = {kind: entry_card(base | {"kind": kind}).split(":")[0] for kind in ("expense", "income", "transfer")}
    assert labels == {"expense": "• Pago a", "income": "• Recebido de", "transfer": "• Transferido para"}


def test_payment_methods_are_named_as_people_name_them():
    def method(**entry) -> str:
        return entry_card({"id": 7, "kind": "expense", "amount": 100, "counterparty": "Loja", "category": "Compras"} | entry).splitlines()[4]

    assert method(method="credit_card") == "• Forma de pagamento: <b>Crédito</b>"
    assert method(method="credit_card", installments=3) == "• Forma de pagamento: <b>Crédito em 3x</b>"
    assert method(method="credit_card", installments=1) == "• Forma de pagamento: <b>Crédito</b>"
    assert method(method="direct_debit") == "• Forma de pagamento: <b>Débito automático</b>"
    assert method(method="ted") == "• Forma de pagamento: <b>TED</b>"
    # Recorded without one: said as it is, not as a blank.
    assert method(method="unknown") == "• Forma de pagamento: <i>não informada</i>"


def test_what_is_not_known_yet_is_marked_and_so_is_an_entry_not_recorded_yet():
    assert entry_card({"kind": "expense", "amount": 45, "currency": "BRL", "date": dt.date(2026, 12, 2), "counterparty": None, "category": "Restaurantes", "method": "pix"}) == (
        "• Pago a: <i>a informar</i>\n"
        "• Valor: <b>R$ 45,00</b>\n"
        "• Data: <b>02/12/2026</b>\n"
        "• Categoria: <b>Restaurantes</b>\n"
        "• Forma de pagamento: <b>Pix</b>\n"
        "• Lançamento: <i>ainda não registrado</i>"
    )
    # Nothing known at all, not even whether it was paid or received.
    assert entry_card({}).splitlines() == [
        "• Contraparte: <i>a informar</i>", "• Valor: <i>a informar</i>", "• Data: <i>a informar</i>",
        "• Categoria: <i>a informar</i>", "• Forma de pagamento: <i>a informar</i>", "• Lançamento: <i>ainda não registrado</i>",
    ]


def test_names_cannot_break_the_markup():
    shown = entry_card({"id": 1, "kind": "expense", "amount": 10, "counterparty": "H&M <b>loja", "category": "Roupas & calçados", "method": "cash"})
    assert "• Pago a: <b>H&amp;M &lt;b&gt;loja</b>" in shown and "• Categoria: <b>Roupas &amp; calçados</b>" in shown


def test_cards_go_under_the_first_paragraph_of_a_reply():
    assert with_cards("✅ Registrei o almoço, Ana.", ["CARD"]) == "✅ Registrei o almoço, Ana.\n\nCARD"
    assert with_cards("✅ Registrei, Ana.\n\nLancei em 01/12.\n\nCriei a categoria.", ["A", "B"]) == "✅ Registrei, Ana.\n\nA\n\nB\n\nLancei em 01/12.\n\nCriei a categoria."
    assert with_cards("", ["CARD"]) == "CARD"
    assert with_cards("Sem lançamento.\n\nOutra linha.", []) == "Sem lançamento.\n\nOutra linha."
    # A first paragraph that leaves a tag open is not cut in two.
    assert with_cards("<pre>a\n\nb</pre>", ["CARD"]) == "<pre>a\n\nb</pre>\n\nCARD"


# ---- recording, changing, restoring -------------------------------------------------------------


async def test_a_recorded_entry_is_shown_as_its_card_under_what_the_model_said(engine, llm, transport, db, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana.\n\nCriei a categoria Restaurantes."))
    await engine.handle(text(10, "em 01/12 paguei 45 no almoço no sabor mineiro, pix"))

    # One message to Ana: the model's first paragraph, the card, the rest of what it wrote. The
    # card has the day the lunch happened, not the day it was reported.
    [message] = [m for m in transport.raw if m["chat"] == 111]
    assert message["text"] == f"✅ Registrei o almoço, Ana.\n\n{LUNCH_CARD}\n\nCriei a categoria Restaurantes."
    assert "• Data: <b>01/12/2026</b>" in LUNCH_CARD and TODAY != D1
    assert transport.to(111) == ["✅ Registrei o almoço, Ana.\n\nCriei a categoria Restaurantes."]
    assert cards(transport) == [LUNCH_CARD]
    # What is kept of the message is what the model said: the card is rebuilt from the ledger.
    assert await db.fetchval("SELECT text FROM messages WHERE direction = 'out'") == "✅ Registrei o almoço, Ana.\n\nCriei a categoria Restaurantes."
    # The others are shown the same card, under who did it and what was done (see "the other
    # users" below).
    assert transport.raw_to(222) == [f"<b>Ana</b>\n✅ Lançamento registrado: Almoço\n{LUNCH_CARD}"]
    # The model is told, with the saved entry, that the person is shown it.
    assert "Do not write those values or the number again" in llm.tool_results()[0]["shown"]


async def test_the_card_is_there_whatever_the_model_writes(engine, llm, transport, ana):
    # It repeats everything and writes the number: the card is added all the same.
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço no Sabor Mineiro: R$ 45,00 no Pix, em Restaurantes (#1)."))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))
    assert transport.raw[-1]["text"].endswith(f"(#1).\n\n{LUNCH_CARD}")

    # It talks about something else: the entry is shown, nothing is saved in silence.
    llm.queue(use(("record_transaction", SALARY)), say("Aguardo o valor do mercado."))
    await engine.handle(text(11, "recebi 3200 de salário da empresa x por TED, e fui ao mercado"))
    # (Nothing was said about when: the card has the day of the message.)
    assert transport.raw[-1]["text"] == "Aguardo o valor do mercado.\n\n" + card("Empresa X", "R$ 3.200,00", "Salário", "TED", 2, label="Recebido de", date=TODAY)

    # It writes nothing at all: a fixed line stands above the card.
    llm.queue(use(("record_transaction", LUNCH | {"amount": 20, "counterparty": "Padaria Pão Quente", "category": "Padaria"})), say(""))
    await engine.handle(text(12, "20 na padaria pão quente, pix"))
    assert transport.raw[-1]["text"] == "✅ Registrei o lançamento.\n\n" + card("Padaria Pão Quente", "R$ 20,00", "Padaria", "Pix", 3, date=D1)


async def test_several_entries_get_one_card_each_in_the_order_they_were_saved(engine, llm, transport, ana):
    uber = {"kind": "expense", "amount": 18.5, "description": "Uber", "category": "Transporte", "method": "credit_card", "counterparty": "Uber"}
    llm.queue(use(("record_transaction", LUNCH), ("record_transaction", uber), ("record_transaction", SALARY)), say("✅ Registrei os três lançamentos, Ana."))
    await engine.handle(text(10, "almoço 45 pix no sabor mineiro, uber 18,50 no crédito, e recebi 3200 da empresa x por TED"))
    assert transport.raw[-1]["text"] == "\n\n".join([
        "✅ Registrei os três lançamentos, Ana.",
        LUNCH_CARD,
        card("Uber", "R$ 18,50", "Transporte", "Crédito", 2),
        card("Empresa X", "R$ 3.200,00", "Salário", "TED", 3, label="Recebido de"),
    ])
    # With nothing written by the model, one line for all of them.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 54}), ("update_transaction", {"transaction_id": 2, "method": "pix"})), say(""))
    await engine.handle(text(11, "o almoço foi 54 e o uber foi no pix"))
    assert transport.raw[-1]["text"].startswith("✅ Salvei os lançamentos.\n\n• Pago a: <b>Sabor Mineiro</b>\n• Valor: <b>R$ 54,00</b>")
    assert len(cards(transport)) == 5


async def test_a_changed_or_restored_entry_is_shown_as_it_is_now(engine, llm, transport, store, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))

    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "credit_card", "installments": 2, "amount": 54})), say("✅ Corrigi o lançamento."))
    await engine.handle(text(11, "foi 54, no crédito em 2x"))
    assert transport.raw[-1]["text"] == "✅ Corrigi o lançamento.\n\n" + card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Crédito em 2x", 1, date=D1)

    # Moving the day moves the card's.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "date": "2026-11-30"})), say("✅ Corrigi a data."))
    await engine.handle(text(14, "foi dia 30/11"))
    assert transport.raw[-1]["text"] == "✅ Corrigi a data.\n\n" + card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Crédito em 2x", 1, date="30/11/2026")

    await store.set_transaction_status(1, "void")
    llm.queue(use(("restore_transaction", {"transaction_id": 1})), say(""))
    await engine.handle(text(12, "restaura o 1"))
    assert transport.raw[-1]["text"] == "✅ Restaurei o lançamento.\n\n" + card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Crédito em 2x", 1, date="30/11/2026")

    # Recorded and corrected in the same run: one card, with the entry as it ended up, and to
    # the person it was recorded.
    llm.queue(use(("record_transaction", SALARY), ("update_transaction", {"transaction_id": 2, "method": "pix"})), say(""))
    await engine.handle(text(13, "recebi 3200 da empresa x, por pix"))
    assert transport.raw[-1]["text"] == "✅ Registrei o lançamento.\n\n" + card("Empresa X", "R$ 3.200,00", "Salário", "Pix", 2, label="Recebido de")


async def test_what_fails_keeps_its_plain_report(engine, llm, transport, settings, ana):
    # The run broke after saving: the error says what was already done, in a line.
    llm.queue(use(("record_transaction", LUNCH)), RuntimeError("model down"))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))
    assert transport.raw[-1]["text"] == f"{MSG_ERROR}\n\nAções já concluídas:\n• Lançamento #1 registrado: Almoço (Sabor Mineiro) — R$ 45,00, Pix, Restaurantes"
    # The run used up its steps: the same.
    settings.max_steps = 1
    llm.queue(use(("record_transaction", SALARY)))
    await engine.handle(text(11, "recebi 3200 da empresa x por TED"))
    assert transport.raw[-1]["text"].startswith(f"{MSG_EMPTY}\n\nAções já concluídas:\n• Lançamento #2 registrado")
    assert transport.cards == []


# ---- the other users ---------------------------------------------------------------------------


def test_what_the_other_users_read_is_a_line_per_change_and_a_card_per_entry():
    lunch = {"id": 1, "kind": "expense", "amount": "45.00", "currency": "BRL", "date": "2026-12-01", "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
    uber = lunch | {"id": 2, "amount": "30.00", "description": "Uber <ida>", "counterparty": "Uber", "category": "Transporte", "method": "credit_card"}
    recorded, moved = entry_change("registrado", lunch), entry_change("atualizado", uber)

    # One entry: who did it, what was done to what, and the entry's card right under it.
    assert told("Ana", [recorded]) == f"<b>Ana</b>\n✅ Lançamento registrado: Almoço\n{LUNCH_CARD}"
    # What is not an entry stays a line, and lines follow each other.
    assert told("Ana", [Change("Categoria Lanches renomeada para Padaria"), Change("Nota de memória registrada: x < y")]) == (
        "<b>Ana</b>\n✅ Categoria Lanches renomeada para Padaria\n✅ Nota de memória registrada: x &lt; y"
    )
    # Several: each card is set apart from what comes after it and from a card before it.
    uber_card = card("Uber", "R$ 30,00", "Transporte", "Crédito", 2, date=D1)
    assert told("A & B", [recorded, moved, Change("Categoria Lanches renomeada para Padaria")]) == (
        "<b>A &amp; B</b>\n"
        f"✅ Lançamento registrado: Almoço\n{LUNCH_CARD}\n\n"
        f"✅ Lançamento atualizado: Uber &lt;ida&gt;\n{uber_card}\n\n"
        "✅ Categoria Lanches renomeada para Padaria"
    )
    assert told("Ana", [Change("Categoria Lanches renomeada para Padaria"), recorded]) == (
        f"<b>Ana</b>\n✅ Categoria Lanches renomeada para Padaria\n\n✅ Lançamento registrado: Almoço\n{LUNCH_CARD}"
    )
    # An entry changed more than once is told once, where it first was, as what was first done
    # to it and as it was left.
    fixed = entry_change("atualizado", lunch | {"amount": "54.00", "description": "Almoço de domingo"})
    assert told("Ana", [recorded, moved, fixed]) == (
        "<b>Ana</b>\n"
        "✅ Lançamento registrado: Almoço de domingo\n" + card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Pix", 1, date=D1) + "\n\n"
        f"✅ Lançamento atualizado: Uber &lt;ida&gt;\n{uber_card}"
    )


async def test_the_other_users_are_shown_the_card_of_every_entry_that_changes(engine, llm, transport, store, ana, bruno):
    # Recorded: Bruno reads the same card Ana does, with no line about her subject.
    no_method = {key: value for key, value in LUNCH.items() if key != "method"}
    llm.queue(use(("record_transaction", no_method)), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "em 01/12 paguei 45 no almoço no sabor mineiro"))
    pending = card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date=D1)
    assert transport.raw_to(222) == [f"<b>Ana</b>\n✅ Lançamento registrado: Almoço\n{pending}"]
    assert cards(transport, 222) == cards(transport, 111) == [pending]

    # Changed, by Bruno: now Ana is the other user, and reads the entry as it is now.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "amount": 54, "method": "credit_card", "installments": 2})), say("✅ Corrigi o lançamento."))
    await engine.handle(text(20, "o almoço #1 foi 54, em 2x no crédito", sender=BRUNO))
    changed = card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Crédito em 2x", 1, date=D1)
    assert transport.raw_to(111)[-1] == f"<b>Bruno</b>\n✅ Lançamento atualizado: Almoço\n{changed}"

    # Restored.
    await store.set_transaction_status(1, "void")
    llm.queue(use(("restore_transaction", {"transaction_id": 1})), say("✅ Restaurei o lançamento."))
    await engine.handle(text(11, "restaura o 1"))
    assert transport.raw_to(222)[-1] == f"<b>Ana</b>\n✅ Lançamento restaurado: Almoço\n{changed}"

    # Deleted, with the key and the "sim": the card of what is no longer in the ledger. Ana
    # herself gets the result in a line, as before.
    llm.queue(use(("delete_transaction", {"transaction_id": 1, "reason": "lançado errado"})))
    await engine.handle(text(12, "apaga o lançamento 1"))
    await engine.handle(text(13, KEY))
    await engine.handle(text(14, "sim"))
    assert transport.raw_to(222)[-1] == f"<b>Ana</b>\n✅ Lançamento excluído: Almoço\n{changed}"
    assert transport.to(111)[-1] == "✅ Lançamento #1 excluído: Almoço (Sabor Mineiro) — R$ 54,00, crédito, Restaurantes"


async def test_correcting_an_excluded_entry_offers_to_restore_it(engine, llm, transport, store, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))
    await store.set_transaction_status(1, "void")
    told = len(transport.to(222))

    correction = ("update_transaction", {"transaction_id": 1, "amount": 54})
    offer = "O lançamento #1 está excluído, então não o corrigi. Quer que eu o restaure com o valor de R$ 54,00?"
    llm.queue(
        use(correction),
        use(("ask_question", {"question": offer, "options": ["Restaurar", "Deixar excluído"], "transaction_id": 1})),
    )
    await engine.handle(text(11, "o almoço #1 foi 54"))
    assert "is deleted" in llm.tool_results()[-1]["error"]
    # The question is the whole answer: nothing says that the entry was updated.
    assert offer in transport.to(111)[-1] and "✅" not in transport.to(111)[-1]
    assert len(transport.to(222)) == told
    assert (await store.get_transaction(1))["amount"] == "45.00"

    llm.route('{"thread": 2}')
    llm.queue(use(("restore_transaction", {"transaction_id": 1})), use(correction), say("✅ Restaurei e corrigi o lançamento."))
    await engine.handle(text(12, "pode restaurar"))
    entry = await store.get_transaction(1)
    assert (entry["status"], entry["amount"]) == ("confirmed", "54.00")
    shown = card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Pix", 1, date=D1)
    assert shown in transport.raw_to(111)[-1] and shown in transport.raw_to(222)[-1]


async def test_one_notice_tells_everything_a_run_did(engine, llm, transport, ana, bruno):
    # Two entries, one of them corrected in the same run, and a category renamed.
    llm.queue(
        use(
            ("record_transaction", SALARY | {"date": "2026-12-01"}),
            ("record_transaction", LUNCH),
            ("update_transaction", {"transaction_id": 2, "amount": 54}),
            ("rename_category", {"category": "Restaurantes", "new_name": "Comer fora"}),
        ),
        say("✅ Registrei os dois, Ana."),
    )
    await engine.handle(text(10, "recebi 3200 da empresa x por TED e paguei 54 no almoço no sabor mineiro, pix"))
    salary = card("Empresa X", "R$ 3.200,00", "Salário", "TED", 1, label="Recebido de", date=D1)
    # (The lunch's card was made when it was corrected, before the category got its new name:
    # each card is the entry as the tool that last touched it left it.)
    lunch = card("Sabor Mineiro", "R$ 54,00", "Restaurantes", "Pix", 2, date=D1)
    assert transport.raw_to(222) == [
        "<b>Ana</b>\n"
        f"✅ Lançamento registrado: Salário\n{salary}\n\n"
        f"✅ Lançamento registrado: Almoço\n{lunch}\n\n"
        "✅ Categoria Restaurantes renomeada para Comer fora"
    ]
    # Ana's own message has the same two cards.
    assert cards(transport, 111) == [salary, lunch]


async def test_a_run_that_fails_after_saving_still_shows_the_others_the_card(engine, llm, transport, ana, bruno):
    llm.queue(use(("record_transaction", LUNCH)), RuntimeError("model down"))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))
    # To Ana, the error with what was done, in a line; to Bruno, the entry like any other.
    assert transport.raw_to(111) == [f"{MSG_ERROR}\n\nAções já concluídas:\n• Lançamento #1 registrado: Almoço (Sabor Mineiro) — R$ 45,00, Pix, Restaurantes"]
    assert transport.raw_to(222) == [f"<b>Ana</b>\n✅ Lançamento registrado: Almoço\n{LUNCH_CARD}"]


# ---- entries that still need something from the person ------------------------------------------


async def test_an_entry_recorded_without_its_payment_method_shows_it_as_not_given(engine, llm, transport, db, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Qual foi a forma de pagamento?", "options": ["Pix", "Crédito"], "transaction_id": 1})),
        say("✅ Registrei o almoço, Ana."),
    )
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro"))
    answer, question = transport.raw
    assert answer["text"] == "✅ Registrei o almoço, Ana.\n\n" + card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date=D1)
    # The question comes right under that card, so it does not repeat it.
    said, line = question["text"].split("\n\n")
    assert said == "Qual foi a forma de pagamento?" and waiting(1).match(to_plain(line))

    # The tap completes the entry, and the answer shows it complete.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Atualizei o lançamento."))
    await engine.handle(tap(1, 0))
    assert transport.edits == [(question["id"], "Qual foi a forma de pagamento?\n\n✅ <b>Pix</b>")]
    assert transport.raw[-1]["text"] == f"✅ Atualizei o lançamento.\n\n{LUNCH_CARD}\n\n<i>Assunto 1 resolvido.</i>"


async def test_an_entry_that_cannot_be_recorded_yet_is_shown_above_the_question(engine, llm, transport, store, db, ana, bruno):
    # Where the lunch was is missing: nothing can be recorded. The model asks, and passes what
    # it already knows of the entry.
    known = {"kind": "expense", "amount": 45, "category": "Restaurantes", "method": "pix"}
    llm.queue(use(("ask_question", {"question": "Onde foi o almoço, Ana?", "options": ["Sabor Mineiro", "iFood"], "entry": known})))
    await engine.handle(text(10, "paguei 45 no almoço, pix"))

    # The only message: the entry as far as it is known, the question, and until when nheww waits.
    [question] = transport.raw
    # Nothing was said about when, so the day shown is the day of the message, which is the day
    # the entry will get.
    draft = card("", "R$ 45,00", "Restaurantes", "Pix", date=TODAY)
    shown, asked, line = question["text"].split("\n\n")
    assert shown == draft == (
        f"• Pago a: <i>a informar</i>\n• Valor: <b>R$ 45,00</b>\n• Data: <b>{TODAY}</b>\n• Categoria: <b>Restaurantes</b>\n"
        "• Forma de pagamento: <b>Pix</b>\n• Lançamento: <i>ainda não registrado</i>"
    )
    assert asked == "Onde foi o almoço, Ana?" and waiting(1).match(to_plain(line))
    assert [label for label, _ in question["buttons"]] == ["Sabor Mineiro", "iFood"]
    assert await store.find_transactions() == [] and transport.to(222) == []
    assert len(llm.requests) == 1  # the run ended at the question

    # The tap rewrites the question with its answer, and the card stays above it.
    lunch = LUNCH | {"description": "Almoço no Sabor Mineiro"}
    llm.queue(use(("record_transaction", lunch)), say("✅ Registrei o almoço, Ana."))
    await engine.handle(tap(1, 0))
    assert transport.edits == [(question["id"], f"{draft}\n\nOnde foi o almoço, Ana?\n\n✅ <b>Sabor Mineiro</b>")]
    # The model, in the run that got the answer, read the conversation without any card in it.
    assert "Onde foi o almoço, Ana?" in llm.last_context
    assert "• " not in llm.last_context and "a informar" not in llm.last_context
    # And now the entry exists, with its number.
    assert transport.raw_to(111)[-1] == f"✅ Registrei o almoço, Ana.\n\n{LUNCH_CARD}\n\n<i>Assunto 1 resolvido.</i>"


async def test_a_typed_answer_to_such_a_question_is_routed_with_the_card_in_plain_words(engine, llm, transport, store, ana):
    # The model knows the day (the message says it was the day before yesterday) and passes it.
    llm.queue(use(("ask_question", {"question": "Esse Pix de R$ 150,00 foi referente a quê?", "entry": {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix", "date": "2026-11-30"}})))
    await engine.handle(text(10, "em 30/11 fiz um pix de 150 pra ronalda"))
    assert cards(transport) == [card("Ronalda", "R$ 150,00", "", "Pix", date="30/11/2026")]

    # A second subject is waiting too, so the router's model is asked: it reads the pending
    # question with its card as plain text, without markup.
    llm.route('{"thread": 1}')
    llm.queue(use(("record_transaction", {"kind": "expense", "amount": 150, "description": "Diarista", "category": "Diarista", "method": "pix", "counterparty": "Ronalda"})), say("✅ Registrei o pagamento à Ronalda."))
    await engine.handle(text(11, "ela é a diarista"))
    assert len(llm.routed) == 1 and "• Pago a: Ronalda" in llm.routed[0] and "<b>" not in llm.routed[0]
    assert transport.raw[-1]["text"].startswith("✅ Registrei o pagamento à Ronalda.\n\n" + card("Ronalda", "R$ 150,00", "Diarista", "Pix", 1))


async def test_a_question_about_an_entry_recorded_earlier_shows_that_entry(engine, llm, transport, ana):
    llm.queue(
        use(("record_transaction", LUNCH | {"method": "unknown"}), ("ask_question", {"question": "Qual foi a forma de pagamento?", "transaction_id": 1})),
        say("✅ Registrei o almoço, Ana."),
    )
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro"))

    # She answers something that does not settle it, and the model asks again about entry #1,
    # which this run did not touch: the question, the only message, carries the entry's card.
    llm.route('{"thread": 1}')
    llm.queue(use(("ask_question", {"question": "E o almoço, foi no Pix ou no cartão?", "transaction_id": 1})))
    await engine.handle(text(11, "não lembro agora"))
    question = transport.raw[-1]
    assert len(transport.raw) == 3 and llm.script == []
    shown, asked, line = question["text"].split("\n\n")
    assert shown == card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "", 1, date=D1) and asked == "E o almoço, foi no Pix ou no cartão?"
    assert waiting(1).match(to_plain(line))


async def test_a_quoted_card_tells_the_model_which_entry_is_meant(engine, llm, transport, ana):
    llm.queue(use(("record_transaction", LUNCH)), say("✅ Registrei o almoço, Ana."))
    await engine.handle(text(10, "paguei 45 no almoço no sabor mineiro, pix"))
    sent = transport.raw[-1]
    # Later she uses Telegram's reply on that message: Telegram quotes it as plain text, card
    # included, and that is how the model knows it is about entry #1.
    llm.queue(use(("update_transaction", {"transaction_id": 1, "method": "debit_card"})), say("✅ Corrigi o lançamento."))
    await engine.handle(text(11, "foi no débito", reply_to_message_id=sent["id"], quoted=to_plain(sent["text"])))
    assert "• Lançamento: #1" in llm.last_context
    assert transport.raw[-1]["text"] == "✅ Corrigi o lançamento.\n\n" + card("Sabor Mineiro", "R$ 45,00", "Restaurantes", "Débito", 1, date=D1)


# ---- the tool and the instructions ---------------------------------------------------------------


async def test_the_question_tool_takes_what_is_known_of_an_entry(store, settings, ana):
    thread = await store.create_thread(ana.id, ana.chat_id)
    toolbox = Toolbox(store, settings, RunState(thread, ana, dt.datetime.now(settings.tz)), [ana])
    schema = next(t["function"]["parameters"] for t in toolbox.schemas if t["function"]["name"] == "ask_question")
    assert set(schema["properties"]["entry"]["properties"]) == {"kind", "amount", "date", "counterparty", "category", "method"}
    assert schema["required"] == ["question"] and "required" not in schema["properties"]["entry"]
    assert "cannot record yet" in schema["properties"]["entry"]["description"]

    asked = json.loads(await toolbox.call("ask_question", json.dumps({"question": "Onde foi?", "entry": {"kind": "expense", "amount": "45,90"}})))
    assert asked["ok"] is True
    [question] = toolbox.run.outbox
    assert isinstance(question, OutQuestion) and question.transaction_id is None
    # With no day given, the entry is shown with the day of the message it came in.
    assert question.entry == {
        "kind": "expense", "amount": Decimal("45.90"), "date": toolbox.run.input_at.date(),
        "counterparty": None, "category": None, "method": None, "currency": "BRL",
    }
    assert toolbox.only_asked  # still a run that only asked
    toolbox.run.outbox.clear()
    await toolbox.call("ask_question", json.dumps({"question": "Onde foi?", "entry": {"amount": 10, "date": "2026-11-30"}}))
    assert toolbox.run.outbox[0].entry["date"] == dt.date(2026, 11, 30)

    # An unknown field is refused, like any other bad argument.
    toolbox.run.outbox.clear()
    refused = json.loads(await toolbox.call("ask_question", json.dumps({"question": "Onde foi?", "entry": {"valor": 45}})))
    assert refused["ok"] is False and toolbox.run.outbox == []


def test_the_model_is_told_that_the_list_is_not_its_to_write():
    assert "shown to the person by the system itself, as a fixed list" in SYSTEM_PROMPT
    assert "You never write that list" in SYSTEM_PROMPT
    assert "no amount, no date, no category, no payment method, no number" in SYSTEM_PROMPT
    assert "pass in `entry` everything you already know of the entry" in SYSTEM_PROMPT
    # The old instruction to write the number and the values in the sentence is gone.
    assert "(#31)" not in SYSTEM_PROMPT and "R$ 45,00 no Pix, em Restaurantes" not in SYSTEM_PROMPT


async def test_the_router_reads_a_pending_question_without_markup(store, llm, ana):
    thread = await store.create_thread(ana.id, 111)
    await store.add_message(thread_id=thread, chat_id=111, direction="in", kind="text", tg_message_id=10, user_id=ana.id, text="paguei 45 no almoço")
    await store.add_question(thread, None, card("", "R$ 45,00", "Restaurantes", "Pix") + "\n\nOnde foi o almoço?", [])
    await store.wait_on_thread(thread, dt.datetime.now(dt.UTC) + dt.timedelta(minutes=10))
    llm.route('{"thread": 1}')
    await Router(store, llm).route(ana, text(11, "no sabor mineiro"), dt.datetime.now(dt.UTC))
    assert "• Valor: R$ 45,00" in llm.routed[0] and "Onde foi o almoço?" in llm.routed[0] and "<" not in llm.routed[0]
