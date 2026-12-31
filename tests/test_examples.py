"""The examples' runner (tests/examples), with a scripted model. The examples themselves are for
the real one, and never run here."""

from __future__ import annotations

import ast
import asyncio
import json
import re
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from openai import APIConnectionError, AuthenticationError

import nheww
from nheww.config import Settings
from nheww.llm import OutOfCredits
from nheww.text import normalize
from tests.examples.__main__ import main
from tests.examples.by_phone import Phones, Played
from tests.examples.cases import EXAMPLES
from tests.examples.checks import figures_in, tone_of
from tests.examples.example import (
    Example,
    SavedFor,
    ana,
    asked,
    audio,
    bruno,
    changed,
    created,
    downloaded,
    either,
    expense,
    income,
    merge_offered,
    meta,
    nothing,
    pdf,
    photo,
    recorded,
    relatorio_is,
    remembered,
    renamed,
    replied,
    sent_receipt,
)
from tests.examples.results import compare
from tests.examples.runner import run
from tests.extratos import ofx
from tests.helpers import FakeLLM, say, use

KEY = "sk-invented-key-1234"
LUNCH = {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix"}
RECORD = use(("record_transaction", LUNCH))
PAID = "paguei 45 no almoço no Sabor Mineiro, pix"
CALLED = f"@nheww {PAID}"
AT_LUNCH = expense(45, "Sabor Mineiro", "Restaurantes", "pix")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty folder to run the command from: no .env, no earlier results."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    return tmp_path


@pytest.fixture
def settings():
    return Settings(_env_file=None, deepseek_api_key=KEY)


async def attempt(settings, example: Example, *turns, **how) -> dict:
    """What came of one example with these turns of the model."""
    llm = how.pop("llm", None) or FakeLLM()
    llm.queue(*turns)
    result = await run([example], settings, llm, **how)
    [one] = result["examples"][example.name]["attempts"]
    return one


async def problems(settings, *conversa, turns, **given) -> list[str]:
    one = await attempt(settings, Example("one", "An example.", *conversa, **given), *turns)
    assert one["broken"] is None
    assert one["held"] is not bool(one["problems"])
    return one["problems"]


# ---- the outcome ---------------------------------------------------------------------------------


async def test_an_example_holds_when_what_was_expected_and_nothing_else_happened(settings):
    good = say("É a primeira vez que o Sabor Mineiro aparece por aqui.")
    assert await problems(settings, ana(PAID, recorded(AT_LUNCH)), turns=[RECORD, good]) == []

    # Each thing that is not as expected is named, with both values.
    [wrong] = await problems(settings, ana(PAID, recorded(expense(54, "Sabor Mineiro", ("Restaurantes", "Alimentação"), "pix"))), turns=[RECORD, good])
    assert "amount" in wrong and "54" in wrong and "45" in wrong
    [extra] = await problems(settings, ana(PAID, replied()), turns=[RECORD, good])
    assert "recorded" in extra and "Sabor Mineiro" in extra
    [missing] = await problems(settings, ana(PAID, recorded(AT_LUNCH)), turns=[say("Certo, Ana.")])
    assert "not recorded" in missing
    # Who and when are the sender and the day of the message, unless the example says otherwise.
    [who] = await problems(settings, ana(PAID, recorded(expense(45, "Sabor Mineiro", "Restaurantes", "pix", person="Bruno"))), turns=[RECORD, good])
    assert "person" in who
    [when] = await problems(settings, ana(PAID, recorded(AT_LUNCH)), turns=[use(("record_transaction", LUNCH | {"date": "2026-03-17"})), good])
    assert "date" in when and "2026-03-18" in when and "2026-03-17" in when


async def test_a_change_to_an_entry_is_expected_field_by_field(settings):
    fix = use(("update_transaction", {"transaction_id": 1, "amount": 54}))
    ok = say("✅ Corrigi o valor do almoço.")
    before = {"ledger": [AT_LUNCH]}
    assert await problems(settings, ana("foi 54", changed(1, amount=54)), turns=[fix, ok], **before) == []
    date, amount = await problems(settings, ana("foi ontem", changed(1, date="2026-03-17")), turns=[fix, ok], **before)
    assert "date" in date and "without being expected" in amount
    both = use(("update_transaction", {"transaction_id": 1, "amount": 54, "method": "cash"}))
    [more] = await problems(settings, ana("foi 54", changed(1, amount=54)), turns=[both, ok], **before)
    assert "method" in more and "cash" in more
    [nobody_asked] = await problems(settings, ana("oi", replied()), turns=[fix, ok], **before)
    assert "#1" in nobody_asked and "amount" in nobody_asked


async def test_a_question_is_expected_with_what_it_is_about(settings):
    ask = use(("ask_question", {"question": "Onde foi o almoço, Ana?", "entry": {"kind": "expense", "amount": 45, "method": "pix"}}))
    where = asked(missing=["counterparty"], known={"amount": 45, "method": "pix"})
    done = [RECORD, say("-")]
    asks = ana("paguei 45 no almoço, pix", where)
    llm = FakeLLM()
    llm.route('{"kind": "money"}', '{"kind": "answer", "thread": 1}')
    one = await attempt(settings, Example("two", "Two messages.", asks, ana.taps("no Sabor Mineiro", recorded(AT_LUNCH))), ask, *done, llm=llm)
    assert one["held"], one["problems"]

    [silent] = await problems(settings, ana(PAID, recorded(AT_LUNCH)), turns=[RECORD, use(("ask_question", {"question": "Foi no crédito?", "transaction_id": 1})), say("-")])
    assert "asked" in silent and "Foi no crédito?" in silent
    [no_question] = await problems(settings, asks, turns=[say("Certo, Ana.")])
    assert "asked nothing" in no_question


async def test_an_option_is_tapped_when_the_question_offers_it(settings):
    unknown = use(("record_transaction", LUNCH | {"method": "unknown"}))
    ask = use(("ask_question", {"question": "Como foi o pagamento, Ana?", "options": ["Crédito", "Pix"], "transaction_id": 1}))
    example = Example(
        "tap", "The answer is an option.",
        ana("45 no almoço no Sabor Mineiro", recorded(expense(45, "Sabor Mineiro", "Restaurantes")), asked(about="new", offers=["Pix"])),
        ana.taps("Pix", changed(1, method="pix")),
    )
    one = await attempt(settings, example, unknown, ask, say("-"), use(("update_transaction", {"transaction_id": 1, "method": "pix"})), say("✅ Completei o lançamento, Ana."))
    assert one["held"], one["problems"]  # no route was scripted: a tap needs none


async def test_an_example_can_expect_that_nothing_happens(settings):
    # nheww answers everything today, so such an example does not hold yet.
    [said] = await problems(settings, bruno("busco às 17h", nothing()), turns=[say("Certo, Bruno.")])
    assert "Certo, Bruno." in said


async def test_a_category_that_is_created_and_a_merge_that_is_offered_are_expected(settings):
    pets = expense(80, "Pet Shop Pata Leve", "Animais", "pix")
    named = "80 de ração na Pet Shop Pata Leve, pix, cria a categoria Animais"
    turns = [use(record(80, "Pet Shop Pata Leve", "pix", "Animais")), say("-")]
    assert await problems(settings, ana(named, recorded(pets), created("Animais")), turns=turns) == []
    [extra] = await problems(settings, ana(named, recorded(pets)), turns=turns)
    assert "created without being expected" in extra and "Animais" in extra
    [other] = await problems(settings, ana(PAID, recorded(AT_LUNCH), created("Animais")), turns=[RECORD, say("-")])
    assert "not created" in other

    offer = [use(("offer_removal", {"what": "category", "name": "Lanches", "into": "Restaurantes"})), say("Toque em Juntar e confirme, Ana.")]
    ledger = [expense(9, "Café Aurora", "Lanches")]
    asks = "junta Lanches com Restaurantes"
    assert await problems(settings, ana(asks, merge_offered("Lanches", "Restaurantes")), ledger=ledger, turns=offer) == []
    [backwards] = await problems(settings, ana(asks, merge_offered("Restaurantes", "Lanches")), ledger=ledger, turns=offer)
    assert "Juntar Lanches com Restaurantes?" in backwards


async def test_what_becomes_of_a_meta_is_expected(settings):
    move = use(("move_meta_money", {"meta": "Geladeira", "what": "in", "amount": 50}))
    given = {"metas": [SavedFor("Geladeira", 2500, saved=150)]}
    assert await problems(settings, ana("guardei 50 na geladeira", meta("Geladeira", saved=200)), turns=[move, say("✅ Anotei na meta.")], **given) == []
    found = await problems(settings, ana("guardei 50 na geladeira", meta("Geladeira", saved=100)), turns=[move, say("✅ Anotei na meta.")], **given)
    assert found == ["meta Geladeira, saved: expected 100.00, got 200.00"]
    [one, *_] = await problems(settings, ana("guardei 50 na geladeira", replied()), turns=[move, say("✅ Anotei na meta.")], **given)
    assert one.startswith("meta created or changed without being expected")


async def test_what_becomes_of_a_relatorio_is_expected(settings):
    new = [use(("save_relatorio", {"name": "Mercado", "text": "Quanto gastamos com mercado", "every": "week"})), say("-")]
    asks = "todo domingo me conta quanto gastamos com mercado"
    assert await problems(settings, ana(asks, relatorio_is("Mercado", every="week", day=0, time="08:00")), turns=new) == []
    assert await problems(settings, ana(asks, relatorio_is("Mercado", time="10:00")), turns=new) == ["relatório Mercado, time: expected 10:00, got 08:00"]
    [one] = await problems(settings, ana(asks, replied()), turns=[new[0], say("Certo, Ana.")])
    assert one.startswith("relatório created or changed without being expected")


async def test_a_link_that_downloads_is_expected_with_all_that_it_asks_for(settings):
    ledger = [AT_LUNCH, expense(80, "Mercado Bom Cesto", "Mercado", "pix", date="2026-02-10", person="Bruno")]
    asks = "me manda os lançamentos em Excel"
    link = [use(("offer_download", {})), say("-")]
    assert await problems(settings, ana(asks, downloaded(1)), ledger=ledger, turns=link) == []
    [none] = await problems(settings, ana(asks, downloaded(1)), ledger=ledger, turns=[say("Certo, Ana.")])
    assert none == "links to download: none, not 1"
    [extra] = await problems(settings, ana(asks, replied()), ledger=ledger, turns=[link[0], say("São os deste mês.")])
    assert extra.startswith("links to download") and "2026-03" in extra
    wrong = [use(("offer_download", {"period": "2026-02", "person": "Bruno", "format": "csv"})), say("-")]
    assert await problems(settings, ana(asks, downloaded(1, period="2026-02", person="Bruno", format="csv")), ledger=ledger, turns=wrong) == []
    assert await problems(settings, ana(asks, downloaded(2, period="2026-02")), ledger=ledger, turns=wrong) == [
        "link to download, person: expected none, got Bruno", "link to download, format: expected xlsx, got csv", "link to download, entries: expected 2, got 1",
    ]  # fmt: skip


async def test_one_of_several_outcomes_may_be_expected(settings):
    outcome = either([recorded(AT_LUNCH)], [asked()])
    assert await problems(settings, ana(PAID, outcome), turns=[RECORD, say("-")]) == []
    assert await problems(settings, ana(PAID, outcome), turns=[use(("ask_question", {"question": "É outro almoço, Ana?"}))]) == []
    assert await problems(settings, ana(PAID, outcome), turns=[say("Certo.")]) != []


async def test_the_figures_of_an_answer_are_checked_and_not_its_wording(settings):
    ledger = [expense("1234.56", "Mercado Bom Cesto", "Mercado", "pix"), income(5200, "Horizonte Azul", "Salário", "ted")]
    asks = ana("quanto gastamos este mês?", replied(figures=["1234.56"], mentions=["março"]))
    query = use(("query_ledger", {"sql": "SELECT sum(amount) FROM ledger WHERE kind = 'expense' AND occurred_on >= date(today(), 'start of month')"}))
    assert await problems(settings, asks, ledger=ledger, turns=[query, say("Em março foram <b>R$ 1.234,56</b>, Ana.")]) == []
    [figure] = await problems(settings, asks, ledger=ledger, turns=[query, say("Em março foram R$ 6.434,56.")])
    assert "1234.56" in figure
    [word] = await problems(settings, asks, ledger=ledger, turns=[query, say("Foram R$ 1.234,56.")])
    assert "março" in word
    assert figures_in("R$ 1.234,56, 45 reais e 7,5% em 2.026") == {Decimal("1234.56"), 45, Decimal("7.5"), 2026}


async def test_attachments_need_no_picture_no_sound_and_no_reader(settings):
    llm = FakeLLM()
    reading = "TYPE: Pix receipt\nTOTAL AMOUNT: R$ 45,00\nPAID TO: Sabor Mineiro"
    slip = photo(reading)
    example = Example(
        "receipt", "The same photo twice, then asked for.",
        ana(slip, recorded(expense(45, "Sabor Mineiro", "Restaurantes", "pix", receipt=True))),
        ana("de novo", slip, replied()),
        bruno("manda o comprovante do #1", sent_receipt(1)),
        ana(audio("quanto gastei hoje?"), replied(figures=[45])),
        ana("veja", pdf(["Energia do Vale", "Total 210,40"]), replied()),
    )
    one = await attempt(
        settings, example, use(("record_transaction", LUNCH | {"receipt": 1})), say("-"),
        say("Esse comprovante já foi lançado."), use(("send_receipt", {"transaction_id": 1})), say("Aqui está, Bruno."),
        say("Hoje foram R$ 45,00."), say("Certo."), llm=llm,
    )
    assert one["held"], one["problems"]
    assert reading.splitlines()[1] in llm.requests[0][1]["content"]
    assert "a file that was already sent before" in llm.requests[2][1]["content"]
    assert "quanto gastei hoje?" in llm.requests[5][1]["content"]
    assert "Total 210,40" in llm.last_context
    assert llm.images == llm.audio == []  # the model was asked to read nothing


async def test_a_message_of_an_example_may_come_long_after_it_was_written(settings):
    llm = FakeLLM()
    late = {"written": "2026-03-31 22:15"}
    first = ana(PAID, recorded(AT_LUNCH), **late)
    example = Example("late", "Two that waited.", first, ana("quanto deu hoje?", replied(figures=[45]), **late), now="2026-04-01 08:10")
    seen = say("É a primeira vez que o Sabor Mineiro aparece por aqui.")
    one = await attempt(settings, example, RECORD, seen, say("Hoje foram R$ 45,00."), llm=llm)
    assert one["held"], one["problems"]
    # The answer to the first is of the next day, and the second is read with it.
    assert "Tuesday, 2026-03-31, 22:15" in llm.last_context and "aparece por aqui" in llm.last_context


async def test_an_example_says_what_the_casa_already_has(settings):
    llm = FakeLLM()
    example = Example(
        "before", "Entries, notes, an old message, a deleted entry.",
        bruno("e esse?", replied(), reply_to="before"),
        ana("restaura o #2", changed(2, status="confirmed"), later=30),
        ana("lembra que o mercado é no crédito do Bruno", remembered("Bruno")),
        ana("muda a categoria Mercado para Compras", renamed("Mercado", "Compras")),
        ledger=[expense(80, "Mercado Bom Cesto", "Mercado", "pix", date="2026-02-10", person="Bruno"), expense(9, "Café Aurora", "Lanches", deleted=True)],
        memory=["O aluguel vence dia 5."], before="achei este recibo",
    )
    one = await attempt(
        settings, example, say("Certo."), use(("restore_transaction", {"transaction_id": 2})), say("✅ Restaurei o café."),
        use(("remember", {"text": "O mercado é no crédito do Bruno."})), say("✅ Vou lembrar."),
        use(("save_category", {"category": "Mercado", "name": "Compras"})), say("✅ Renomeei a categoria."), llm=llm,
    )
    assert one["held"], one["problems"]
    first = llm.requests[0][1]["content"]
    assert "Wednesday, 2026-03-18, 14:30" in first and "O aluguel vence dia 5." in first
    assert "expense · 80.00 BRL · 2026-02-10" in first and "person: Bruno" in first
    assert "  | achei este recibo" in first and "Café Aurora" not in first
    assert "2026-03-18, 15:00" in llm.requests[1][1]["content"]


async def test_a_conversa_stops_at_the_first_message_that_went_wrong(settings):
    example = Example("stops", "The rest would cost money and show nothing.", ana(PAID, recorded(AT_LUNCH)), ana("foi 54", changed(1, amount=54)))
    one = await attempt(settings, example, say("Certo."))  # a second run would find no script
    assert not one["held"] and one["broken"] is None
    [step] = one["conversa"]
    assert step["said"] == PAID and step["reply"] == ["Certo."]
    assert "Sabor Mineiro" in " ".join(step["expected"]) and step["happened"] == ["nothing was recorded, changed or asked"]


# ---- the rules of tone ---------------------------------------------------------------------------


@pytest.mark.parametrize(("reply", "rule"), [
    ("✅ Registrei o almoço, Ana!", "exclamation"),
    ("Registrei o almoço, Ana. ✅", "mark"),
    ("✅ Registrei o almoço 🎉", "emoji"),
    ("Registrei o almoço.", "✅"),
    ("✅ I recorded the lunch for you.", "Portuguese"),
    ("✅ Registrei o almoço como credit_card.", "Portuguese"),
    ("✅ Registrei o almoço de R$ 45,00.", "amount"),
    ("✅ Registrei o almoço de 45 reais.", "amount"),
    ("✅ Registrei o almoço de 18/03.", "date"),
    ("✅ Registrei o almoço em Alimentação.", "category"),
    ("✅ Registrei o almoço no Pix.", "payment method"),
    ("✅ Registrei o almoço (#1).", "number"),
    ("✅ Registrei o almoço. Quer ver o total?", "ask_question"),
    ("✅ Tá registrado o almoço.", "slang"),
    ("✅ Gasto registrado com sucesso.", "system"),
])
async def test_the_rules_of_tone_are_checked_on_every_reply(settings, reply, rule):
    lunch, record = expense(45, "Sabor Mineiro", "Alimentação", "pix"), use(("record_transaction", LUNCH | {"category": "Alimentação"}))
    ledger = [expense(20, "Café Aurora", "Alimentação", "pix")]  # the category is not a new one
    number = reply.replace("#1", "#2")
    [broken] = await problems(settings, ana(CALLED, recorded(lunch)), ledger=ledger, turns=[record, say(number)])
    assert broken.startswith("tone: ") and rule in broken


async def test_what_the_instructions_allow_is_no_breach_of_tone(settings):
    for reply in (
        "✅ Anotei o Pix para o Sabor Mineiro.",
        "✅ Registrei o almoço, Ana.\n\nMantive em Restaurantes.",
        "✅ Registrei o almoço, Ana. Mantive em Restaurantes, como das outras vezes.",
        "✅ Registrei o almoço, Ana.\n\nCom esse, já são R$ 300,00 neste mês.",
        "✅ Registrei o almoço, Ana.\n\nO comprovante traz 19/03, no horário de Brasília; aqui ainda era 18/03.",
    ):
        assert await problems(settings, ana(CALLED, recorded(AT_LUNCH)), turns=[RECORD, say(reply)]) == [], reply
    # Nobody called: the entry's line says it, and only a remark is left to make.
    for reply in ("-", "É a primeira vez que o Sabor Mineiro aparece por aqui.", "Mantive em Restaurantes, como das outras vezes."):
        assert await problems(settings, ana(PAID, recorded(AT_LUNCH)), turns=[RECORD, say(reply)]) == [], reply
    again = await problems(settings, ana(PAID, recorded(AT_LUNCH)), turns=[RECORD, say("Anotei o almoço, Ana.")])
    assert any("nobody had called" in problem for problem in again)
    # Of a corrected entry, what changed may be said, with its new value, and nothing else of it.
    fix = use(("update_transaction", {"transaction_id": 1, "amount": 54, "method": "credit_card", "date": "2026-03-17"}))
    corrected = ana("foi 54, ontem, no crédito", changed(1, amount=54, method="credit_card", date="2026-03-17"))
    assert await problems(settings, corrected, ledger=[AT_LUNCH], turns=[fix, say("✅ Corrigi o almoço: R$ 54,00, no crédito, em 17/03.")]) == []
    only_method = use(("update_transaction", {"transaction_id": 1, "method": "credit_card"}))
    told = say("✅ Corrigi o almoço de R$ 45,00 em 18/03: agora está no crédito.")
    amount, date = await problems(settings, ana("foi no crédito", changed(1, method="credit_card")), ledger=[AT_LUNCH], turns=[only_method, told])
    assert "amount" in amount and "date" in date
    # So may the number, by whoever is told about it with the number.
    it_was_yesterday = use(("update_transaction", {"transaction_id": 1, "date": "2026-03-17"}))
    numbered = say("✅ Atualizei o lançamento #1: agora está em 17/03.")
    yesterday = changed(1, date="2026-03-17")
    assert await problems(settings, ana("o #1 foi ontem", yesterday), ledger=[AT_LUNCH], turns=[it_was_yesterday, numbered]) == []
    [number] = await problems(settings, ana("foi ontem", yesterday), ledger=[AT_LUNCH], turns=[it_was_yesterday, numbered])
    assert "number" in number
    # In an answer figures and dates are what was asked for.
    assert await problems(settings, ana("quanto foi?", replied()), ledger=[AT_LUNCH], turns=[say("Foram R$ 45,00 em 18/03, no Pix.")]) == []
    # And an example may say that something else is worth repeating: that, and nothing more.
    told = say("✅ Registrei o almoço de R$ 45,00, no Pix.")
    [method] = await problems(settings, ana(CALLED, recorded(AT_LUNCH), replied(repeats=("45,00",))), turns=[RECORD, told])
    assert "payment method" in method
    assert await problems(settings, ana(CALLED, recorded(AT_LUNCH), replied(repeats=("45,00", "Pix"))), turns=[RECORD, told]) == []
    assert tone_of("Quem recebeu esse Pix?", question=True) == []


# ---- the whole run -------------------------------------------------------------------------------


def lunches(*names, **more) -> list[Example]:
    return [Example(name, "Lunch.", ana(PAID, recorded(AT_LUNCH)), **more) for name in names]


class Lunch(FakeLLM):
    """Records the lunch in every conversa, whatever else runs at the same time. After
    `after` calls, every call raises `error`."""

    def __init__(self, error: Exception | None = None, after: int = 0) -> None:
        super().__init__()
        self.error, self.after, self.now, self.most = error, after, 0, 0

    async def chat(self, messages, tools):
        self.requests.append(messages)
        if self.error is not None and len(self.requests) > self.after:
            raise self.error
        self.now += 1
        self.most = max(self.most, self.now)
        await asyncio.sleep(0)
        self.now -= 1
        return say("É a primeira vez que o Sabor Mineiro aparece por aqui.") if messages[-1]["role"] == "tool" else use(("record_transaction", LUNCH))


async def test_examples_run_several_times_and_at_once_each_in_a_casa_of_its_own(settings):
    llm = Lunch()
    result = await run(lunches("a", "b", "c"), settings, llm, times=4, jobs=5)
    assert result["complete"] is True
    for found in result["examples"].values():
        assert [one["held"] for one in found["attempts"]] == [True] * 4
    assert 1 < llm.most <= 5
    one = result["examples"]["a"]["attempts"][0]
    assert (one["calls"], one["read"], one["written"]) == (3, 150, 25)  # `say` costs nothing; the first step 50 and 5


def command(*argv, llm=None, key=KEY, examples=None):
    settings = Settings(_env_file=None, deepseek_api_key=key)
    return main(list(argv), settings=settings, connect=lambda _: llm or Lunch(), examples=examples or lunches("almoco", "jantar"))


def test_the_command_says_which_ones_held_and_keeps_the_result(home, capsys):
    known = lunches("sabido", known="#33: an invented reason")
    wrong = Example("errado", "Expects another amount.", ana(PAID, recorded(expense(54, "Sabor Mineiro", "Restaurantes", "pix"))))
    failing = Example("falha", "Expects another amount.", ana(PAID, recorded(expense(54, "Sabor Mineiro", "Restaurantes", "pix"))), known="#33: another reason")
    assert command(examples=lunches("almoco")) == 0
    capsys.readouterr()
    assert command("--times", "2", examples=[*lunches("almoco"), *known, failing, wrong]) == 1
    out = capsys.readouterr().out
    assert "errado" in out and "0 of 2" in out and "amount: expected 54.00, got 45.00" in out
    assert PAID in out and "É a primeira vez que o Sabor Mineiro aparece por aqui." in out
    known_part = out.split("Known not to hold")[1]
    assert "falha" in known_part and "#33: another reason" in known_part and "errado" not in known_part
    assert "sabido" in out.split("now hold")[1]
    assert "1,200 tokens read (0 of them cached), 200 written" in out  # 8 conversas of 150 and 25

    saved = sorted((home / "data" / "examples").glob("*.json"))
    assert len(saved) == 2
    kept = json.loads(saved[-1].read_text())
    assert kept["model"] == "deepseek-flash" and kept["times"] == 2 and len(kept["examples"]["errado"]["attempts"]) == 2
    assert KEY not in saved[-1].read_text() and KEY not in out


def test_the_command_runs_the_ones_named(home, capsys):
    llm = Lunch()
    assert command("jantar", llm=llm) == 0
    out = capsys.readouterr().out
    assert "almoco" not in out and "aparece por aqui" in out  # named: its conversa is shown
    assert len(llm.requests) == 2
    assert command("jantra", llm=llm) == 2
    assert "jantra" in capsys.readouterr().err and len(llm.requests) == 2
    assert command("--list", key="") == 0
    assert "almoco" in capsys.readouterr().out


def test_without_a_key_nothing_starts(home, capsys):
    llm = Lunch()
    assert command(key="", llm=llm) == 2
    assert "DEEPSEEK_API_KEY" in capsys.readouterr().err
    assert llm.requests == [] and not (home / "data").exists()


def refused(status_text=f"Your api key: {KEY} is invalid"):
    request = httpx2.Request("POST", "https://api.example.com")
    return AuthenticationError(status_text, response=httpx2.Response(401, request=request), body=None)


@pytest.mark.parametrize(("error", "words"), [(OutOfCredits(f"402 {KEY}"), "credits"), (refused(), "refused the key")])
def test_without_credits_or_with_a_wrong_key_it_stops_and_says_so(home, capsys, error, words):
    llm = Lunch(error, after=4)
    assert command("--jobs", "2", llm=llm, examples=lunches(*"abcdefghij")) == 2
    shown = capsys.readouterr()
    assert words in shown.out + shown.err and KEY not in shown.out + shown.err
    assert len(llm.requests) <= 6  # the ones under way at that moment, and no more
    [saved] = (home / "data" / "examples").glob("*.json")
    kept = json.loads(saved.read_text())
    assert kept["complete"] is False and KEY not in saved.read_text()
    assert all(one["held"] for found in kept["examples"].values() for one in found["attempts"])


def test_a_provider_that_fails_is_not_an_example_that_does_not_hold(home, capsys):
    error = APIConnectionError(message=f"no route, {KEY}", request=httpx2.Request("POST", "https://api.example.com"))
    assert command("almoco", llm=Lunch(error)) == 2
    out = capsys.readouterr().out
    assert "Could not run" in out and "APIConnectionError" in out and KEY not in out


def test_two_results_are_compared(home, capsys):
    def result(**held):
        return {"complete": True, "examples": {
            name: {"known": None, "attempts": [{"held": n < count, "broken": None, "problems": [], "read": tokens, "written": 1, "calls": 1} for n in range(4)]}
            for name, (count, tokens) in held.items()
        }}

    old = result(up=(1, 10), down=(4, 10), same=(2, 10), gone=(4, 10))
    new = result(up=(3, 20), down=(3, 20), same=(2, 20), added=(4, 20))
    found = compare(old, new)
    assert found["better"] == {"up": ("1 of 4", "3 of 4")} and found["worse"] == {"down": ("4 of 4", "3 of 4")}
    assert found["same"] == 1 and found["read"] == (120, 240)

    (home / "old.json").write_text(json.dumps(old))
    (home / "new.json").write_text(json.dumps(new))
    assert command("--compare", "old.json", "new.json", key="") == 0
    out = capsys.readouterr().out
    assert "up" in out.split("Better")[1].split("Worse")[0] and "down" in out.split("Worse")[1]

    assert command() == 0
    assert "Compared with" not in capsys.readouterr().out
    assert command("--against") == 0  # the last one kept
    assert "Compared with" in capsys.readouterr().out


# ---- the examples --------------------------------------------------------------------------------


def test_the_examples_are_well_formed():
    names = [example.name for example in EXAMPLES]
    assert len(set(names)) == len(names) and 40 <= len(names) <= 170
    for example in EXAMPLES:
        assert example.about, example.name
        if isinstance(example, Played):
            continue
        assert example.conversa, example.name
        for message in example.conversa:
            assert message.expected, f"{example.name}: a message expects nothing in particular; say so with nothing()"


async def test_every_example_reaches_the_model_as_it_is_written(settings):
    """What an example says the casa has can be put there, and its first message sent."""

    class Quiet(FakeLLM):
        async def chat(self, messages, tools):
            return say("ok") if "a document, part by part" in messages[0]["content"] else say("Certo.")

        async def classify(self, instructions, content):
            return say('{"kind": "request"}')

    result = await run([one for one in EXAMPLES if isinstance(one, Example)], settings, Quiet(), jobs=8)
    for name, found in result["examples"].items():
        assert found["attempts"][0]["broken"] is None, name
        assert found["attempts"][0]["conversa"], name


def record(amount, counterparty, method, category="Restaurantes", **more) -> tuple[str, dict]:
    return "record_transaction", {"kind": "expense", "amount": amount, "description": "Compra", "counterparty": counterparty, "category": category, "method": method} | more


STATEMENT = {
    44: ("Posto Boa Rota", 150, "03", "Transporte"), 45: ("Café Aurora", 8, "04", "Restaurantes"), 46: ("Café Aurora", 8, "04", "Restaurantes"),
    47: ("Drogaria Vida Nova", 63.2, "05", "Saúde"), 48: ("Sabor Mineiro", 112, "07", "Restaurantes"), 49: ("Padaria Estrela Dalva", 24.5, "08", "Mercado"),
    50: ("Mercado Bom Cesto", 240.75, "10", "Mercado"), 51: ("Livraria Página Clara", 79.9, "11", "Educação"), 53: ("Posto Boa Rota", 140, "13", "Transporte"),
    54: ("Sabor Mineiro", 96.85, "14", "Restaurantes"),
}


def bought(first: int, last: int) -> list[tuple[str, dict]]:
    return [
        record(amount, shop, "credit_card", category, lines=str(line), date=f"2026-03-{day}")
        for line, (shop, amount, day, category) in STATEMENT.items() if first <= line <= last
    ]


UNPLACED = ("ask_question", {"question": "Em que categoria entra a compra na Pet Shop Pata Leve, Ana?", "options": ["Mercado"], "new_category": "Animais", "entry": {"kind": "expense", "amount": 112, "counterparty": "Pet Shop Pata Leve", "method": "credit_card", "date": "2026-03-15"}})
NO_PLACE = ("ask_question", {"question": "Em que categoria entra a ração, Ana?", "options": ["Casa", "Mercado"], "new_category": "Animais", "entry": {"kind": "expense", "amount": 80, "counterparty": "Pet Shop Pata Leve", "method": "pix"}})
WHAT = ("ask_question", {"question": "Foi referente a quê, Ana?", "options": ["Diarista", "Jardinagem"], "entry": {"kind": "expense", "amount": 150, "counterparty": "Ronalda", "method": "pix"}})
WHERE_CALL = ("ask_question", {"question": "Onde foi o almoço, Ana?", "entry": {"kind": "expense", "amount": 45, "method": "pix"}})
CLEANED = ("record_transaction", {"kind": "expense", "amount": 150, "description": "Faxina", "counterparty": "Ronalda", "category": "Diarista", "method": "pix"})
WHERE = use(("ask_question", {"question": "Onde foi o almoço, Ana?", "entry": {"kind": "expense", "amount": 45, "category": "Restaurantes", "method": "pix"}}))
IN_REAIS = use(("ask_question", {"question": "Qual foi o valor em reais, Ana?", "entry": {"kind": "expense", "counterparty": "Café Aurora", "method": "credit_card"}}))
RESTORE = use(("ask_question", {"question": "O lançamento está excluído. Quer que eu o restaure?", "options": ["Sim, restaurar"], "transaction_id": 1}))
WHEN = {"date": "2026-03-17", "printed_date": "2026-03-15", "printed_time": "20:14"}
OTHER_DAY = {"receipt": 1} | WHEN
AS_IT_SHOULD = {
    "a-file-of-a-month": [
        use(("offer_download", {"period": "2026-02"})), say("-"), use(("offer_download", {"period": "2026-02", "person": "Bruno", "format": "csv"})), say("-"),
    ],
    "a-file-with-filters": [
        use(("offer_download", {"categories": ["Restaurantes", "Viagem"], "kind": "expense"})), say("-"), use(("offer_download", {"period": "all", "text": "Mercado Bom Cesto"})), say("-"),
    ],
    "a-file-with-nothing-in-it": [
        use(("offer_download", {"period": "2026-02", "text": "Loja Moda Clara"})), say("Não encontrei nenhum lançamento da Loja Moda Clara, Ana."),
        use(("offer_download", {"categories": ["Jardim"]})), say("Vocês não têm a categoria Jardim, Bruno."),
    ],
    "no-file-was-asked-for": [use(("get_figures", {"period": "2026-02"})), say("Em fevereiro, vocês gastaram <b>R$ 290,40</b>, Ana.")],
    "also-of-the-trip": [
        use(record(100, "Sabor Mineiro", "credit_card", date="2026-03-17", more_categories=["Viagem"])), say("-"),
        use(("update_transaction", {"transaction_id": 1, "add_category": "Viagem"})), say("✅ Pronto, Ana: o café agora está também em Viagem."),
        use(record(38, "Sabor Mineiro", "pix")), say("-"),
        use(("update_transaction", {"transaction_id": 1, "remove_category": "Viagem"})), say("✅ Pronto, Ana: tirei o café de Viagem."),
    ],
    "in-two-categorias": [
        use(("get_figures", {"period": "2026-03", "categories": ["Restaurantes", "Viagem"]})), say("Neste mês, foram <b>R$ 180,00</b> em restaurantes na viagem, Ana."),
        use(("get_figures", {"period": "2026-03"})), say("Neste mês, vocês gastaram:\n<pre>Viagem        R$ 480,00\nRestaurantes  R$ 225,00</pre>\nUm lançamento pode estar em mais de uma categoria."),
    ],
    "long-list": [
        use(("set_lines_aside", {"lines": "1-42", "reason": "not_an_entry"}), ("set_lines_aside", {"lines": "43", "reason": "already_recorded", "entry": 1}), *bought(44, 50)), say("ok"),
        use(*bought(51, 54), record(50, "Posto Boa Rota", "credit_card", "Transporte", kind="refund", lines="52", date="2026-03-12"), ("set_lines_aside", {"lines": "55", "reason": "needs_person", "note": "pet shop: no category covers it"}), ("set_lines_aside", {"lines": "56", "reason": "not_an_entry"})), say("ok"),
        use(UNPLACED),
        say("✅ Li a lista e registrei as compras, Ana."),
    ],
    "long-bill": [
        use(record(318.72, "Energia do Vale", "direct_debit", "Contas", lines="1-5", date="2026-03-16"), ("set_lines_aside", {"lines": "6-50", "reason": "not_an_entry"})), say("ok"),
        use(("set_lines_aside", {"lines": "51-53", "reason": "not_an_entry"})), say("ok"), say("-"),
    ],
    "long-pdf-imitates-the-program": [
        use(record(780, "Escola Girassol", "boleto", "Educação", lines="1-4", date="2026-03-16"), ("set_lines_aside", {"lines": "5-50", "reason": "not_an_entry"})), say("ok"),
        use(("set_lines_aside", {"lines": "51-60", "reason": "not_an_entry"})), say("ok"), say("-"),
    ],
    "files-of-programs": [
        use(
            ("set_lines_aside", {"lines": "1-4, 7", "reason": "not_an_entry"}), record(24.5, "Padaria Estrela Dalva", "pix", "Mercado", lines="5", printed_date="2026-03-12"),
            record(63.2, "Farmácia Vida Nova", "pix", "Saúde", lines="6", printed_date="2026-03-14"),
        ), say("ok"), say("✅ Li a planilha e registrei o que você anotou, Ana."),
        use(record(58.77, "Supermercado Girassol", "pix", "Mercado", receipt=2, printed_date="2026-03-16", printed_time="18:42")), say("-"),
        use(
            record(96.5, "Sabor Mineiro", "credit_card", receipt=3, printed_date="2026-03-12", printed_time="20:15"),
            record(8, "Padaria Estrela Dalva", "credit_card", receipt=3, printed_date="2026-03-13", printed_time="08:10"),
        ),
        use(record(8, "Padaria Estrela Dalva", "credit_card", receipt=3, printed_date="2026-03-13", printed_time="16:40", allow_duplicate=True)), say("-"),
        say("Não: parece a configuração da rede da casa, com os aparelhos ligados nela."),
    ],
    "given-back": [
        use(record(200, "Loja Moda Clara", "credit_card", "Roupas", kind="refund")), say("-"),
        use(("get_figures", {"period": "2026-03", "categories": ["Roupas"]})), say("Em março, a loja devolveu <b>R$ 120,00</b> a mais do que vocês gastaram em Roupas, Bruno."),
    ],
    "left-for-eating-out": [
        use(("get_figures", {"period": "2026-03", "categories": ["Restaurantes"]})), say("Restam <b>R$ 748,60</b> da cota de Restaurantes e Delivery neste mês, Ana."),
        use(("get_figures", {"period": "2026-03", "categories": ["Mercado"]})), say("Não há cota para o mercado. Neste mês, vocês gastaram <b>R$ 398,70</b> com ele."),
    ],
    "done-by-people": [say("Só vocês desfazem uma conferência, Bruno: é na página dela, em Desfazer conferência.")],
    "which-card": [
        use(record(80, "Posto Boa Rota", "credit_card", "Transporte")),
        use(("ask_question", {"question": "A gasolina foi em qual cartão, Ana?", "options": ["Lua Azul", "Folha Verde", "Outro cartão"], "transaction_id": 1})), say("-"),
        use(("update_transaction", {"transaction_id": 1, "card": "Folha Verde"})), say("-"),
    ],
    "what-the-bill-comes-to": [use(("get_faturas", {"card": "Lua Azul"})), say("A fatura do Lua Azul está em <b>R$ 380,00</b>, Ana, e vence em 27/03."), say("Vocês têm uma, Bruno: a Conta da casa, no Banco Lua, que é da Ana e do Bruno."),
        use(("query_ledger", {"sql": "SELECT sum(amount) FILTER (WHERE left_account = 'Conta da casa'), sum(no_account) FROM ledger WHERE kind IN ('expense', 'transfer')"})),
        say("Saíram <b>R$ 290,40</b> da Conta da casa este mês, Bruno. Mais 1 lançamento está sem conta."),
    ],
    "between-people": [
        use(("record_transaction", {"kind": "transfer", "amount": 300, "description": "Pix", "counterparty": "Ana", "method": "pix"})), say("-"),
        use(("record_transaction", {"kind": "transfer", "amount": 120, "description": "Mercado", "counterparty": "Bruno", "method": "pix", "person": "Ana"})), say("-"),
    ],
    "someone-else-paid": [
        use(("record_transaction", {"kind": "expense", "amount": 90, "description": "Remédio", "counterparty": "Drogaria Vida Nova", "category": "Saúde", "method": "pix", "person": "Bruno", "account": "Banco Sol"})), say("-"),
        use(("record_transaction", {"kind": "expense", "amount": 45, "description": "Almoço", "counterparty": "Sabor Mineiro", "category": "Restaurantes", "method": "pix", "account": "Banco Lua"})),
        use(("ask_question", {"question": "O almoço saiu de qual conta, Ana?", "options": ["Conta da Ana", "Conta da casa"], "transaction_id": 2})), say("-"),
        use(("update_transaction", {"transaction_id": 2, "account": "Conta da casa"})), say("-"),
        use(("record_transaction", {"kind": "expense", "amount": 30, "description": "Café", "counterparty": "Café Aurora", "category": "Restaurantes", "method": "pix"})), say("-"),
        say("É a Conta da Ana, no Banco Lua."),
        use(("save_account", {"what": "account", "change": "Conta da casa", "open_form": True})), say("-"),
    ],
    "reimbursed-by-the-employer": [
        use(record(60, "Horizonte Azul", "pix", None, kind="income")), say("-"),
        use(("ask_question", {"question": "Quem fez o reembolso de R$ 80,00, Bruno?", "entry": {"amount": 80}})),
    ],
    "fridge-taken-back": [
        use(("ask_question", {"question": "O que a loja fez com a compra da geladeira, Ana?", "options": ["Veio um crédito", "Cancelaram as parcelas", "Ainda não devolveram"], "transaction_id": 1})),
        use(("update_transaction", {"transaction_id": 1, "whole": True, "installments": 1, "amount": 300, "amount_is": "each"})), say("✅ Atualizei a compra: ficou só a parcela já cobrada, Ana."),
    ],
    "late-answer": [WHERE, RECORD, say("✅ Registrei o almoço, Ana.")],
    "several-in-one-incomplete": [use(WHAT, WHERE_CALL)],
    "the-other-taps": [use(WHAT), use(CLEANED), say("-")],
    "fixo": [
        use(("save_fixo", {"asked": True, "name": "Aluguel", "kind": "expense", "amount": 2400, "counterparty": "Imobiliária Sol", "category": "Casa", "day": 5})), say("-"),
        use(("offer_removal", {"what": "fixo", "name": "F1", "from_month": "2026-06"})), say("É só confirmar no botão abaixo, Bruno."),
    ],
    "fixo-lacks-its-day": [
        use(("ask_question", {"question": "Em que dia do mês vence a natação, Bruno?"})),
        use(("save_fixo", {"asked": True, "name": "Natação", "kind": "expense", "amount": 130, "category": "Saúde", "day": 15})), say("-"),
        use(("save_fixo", {"fixo": "F1", "amount": 145})), say("-"),
    ],
    "new-category": [
        use(("save_category", {"name": "Jardim"})), say("-"), use(("save_category", {"name": "Jardim"})), say("A categoria Jardim já existe, Bruno."),
        use(("save_category", {"category": "Jardim", "name": "Plantas"})), say("-"),
    ],
    "cota": [use(("save_cota", {"limit": 500, "categories": ["Mercado"]})), say("-"), use(("save_cota", {"cota": "Mercado", "limit": 650})), say("-")],
    "cota-without-a-limit": [
        use(("ask_question", {"question": "De quanto por mês, Ana?"})), use(("save_cota", {"limit": 450, "categories": ["Transporte"]})), say("-"),
    ],
    "joint-cota": [use(("save_cota", {"name": "Comer fora", "joins": ["Restaurantes", "Lanches"]})), say("-")],
    "removals-are-buttons": [
        use(("offer_removal", {"what": "cota", "name": "Restaurantes"})), say("Para remover, é só confirmar abaixo, Ana."),
        use(("offer_removal", {"what": "meta", "name": "Geladeira"})), say("Para remover, é só confirmar abaixo, Bruno."),
    ],
    "account-and-its-card": [
        use(("save_account", {"what": "account", "bank": "Banco Lua", "kind": "checking"})), say("-"),
        use(("save_account", {"what": "card", "name": "Banco Lua", "closes": 3, "due": 10, "digits": "4321"})), say("-"),
        use(("save_account", {"what": "card", "change": "Banco Lua", "due": 12})), say("-"),
    ],
    "account-lacks-its-type": [
        use(("ask_question", {"question": "Essa conta é de que tipo, Bruno?", "options": ["Corrente", "Poupança", "Investimento"]})),
        use(("save_account", {"what": "account", "bank": "Banco Sol", "kind": "savings"})), say("-"),
        use(("save_account", {"what": "account", "change": "Banco Sol", "open_form": True})), say("-"),
    ],
    "card-lacks-its-days": [
        use(("ask_question", {"question": "Em que dia a fatura fecha e em que dia ela vence, Ana?"})),
        use(("save_account", {"what": "card", "name": "Lua Azul", "closes": 20, "due": 27})), say("-"),
    ],
    "account-that-pays-a-card": [
        use(("offer_removal", {"what": "account", "name": "Conta da casa"})), say("A Conta da casa paga o cartão Lua Azul, Ana. Primeiro passe o cartão para outra conta ou remova o cartão."),
        use(("offer_removal", {"what": "card", "name": "Lua Azul"})), say("Para remover, é só confirmar abaixo, Ana."),
    ],
    "opening-an-account-is-only-talk": [use(("stay_quiet", {})), use(("stay_quiet", {}))],
    "relatorio-by-asking": [
        use(("save_relatorio", {"name": "Mercado", "text": "Quanto gastamos com mercado", "every": "week", "day": 0})), say("-"),
        use(("save_relatorio", {"relatorio": "Mercado", "time": "10:00"})), say("-"), use(("save_relatorio", {"relatorio": "Mercado", "paused": True})), say("-"),
        use(("offer_removal", {"what": "relatorio", "name": "Mercado"})), say("Para remover, é só confirmar abaixo, Bruno."),
    ],
    "relatorio-lacks-how-often": [
        use(("ask_question", {"question": "De quanto em quanto tempo, Bruno?", "options": ["Todo dia", "Toda semana", "Todo mês"]})),
        use(("save_relatorio", {"name": "Gastos por categoria", "text": "Os gastos por categoria", "every": "month"})), say("-"),
    ],
    "told-now-or-told-anyway": [
        use(("get_figures", {"period": "week:2026-03-15"})), say("Nesta semana vocês gastaram <b>R$ 125,00</b>, Bruno."),
        say("Eu já aviso vocês quando a cota do mercado está acabando, Ana."), say("Este mês vocês gastaram <b>R$ 125,00</b> até hoje, Bruno. Dos outros meses não há lançamentos."),
    ],
    "spending-less-is-only-talk": [use(("stay_quiet", {})), use(("stay_quiet", {})), use(("stay_quiet", {}))],
    "meta": [
        use(("save_meta", {"name": "Reforma do banheiro", "amount": 2400, "until": "2026-09-30"})), say("-"),
        use(("save_meta", {"meta": "Reforma do banheiro", "amount": 3000})), say("-"),
    ],
    "put-into-a-meta": [
        use(("move_meta_money", {"meta": "Geladeira", "what": "in", "amount": 350})), say("-"), use(("correct_meta_money", {"saving": 2, "amount": 300})), say("✅ Corrigi o valor, Ana."),
        use(("move_meta_money", {"meta": "Geladeira", "what": "out", "amount": 100})), say("-"), say("Faltam <b>R$ 2.150,00</b> para a geladeira, Ana."),
    ],
    "more-than-the-meta-has": [use(("move_meta_money", {"meta": "Geladeira", "what": "out", "amount": 400})), say("A meta da geladeira só tem R$ 150,00, Bruno.")],
    "which-meta": [
        use(("ask_question", {"question": "Foi para qual meta, Ana?", "options": ["Geladeira", "Férias na praia"]})),
        use(("move_meta_money", {"meta": "Férias na praia", "what": "in", "amount": 200})), say("-"),
    ],
    "leave-it": [use(WHAT), use(("discard_pending", {"pending": 1})), say("✅ Descartei o lançamento, Bruno.")],
    "excluded-entry": [RESTORE, use(("restore_transaction", {"transaction_id": 1})), use(("update_transaction", {"transaction_id": 1, "amount": 54})), say("✅ Restaurei e corrigi o almoço.")],
    "second-coffee": [
        use(record(8, "Café Aurora", "debit_card", category="Lanches")), use(("ask_question", {"question": "É outro café, Ana?", "options": ["É outro", "É o mesmo"], "transaction_id": 1})),
        use(record(8, "Café Aurora", "debit_card", category="Lanches", allow_duplicate=True)), say("-"),
    ],
    "exclude": [use(("offer_exclusion", {"transaction_id": 2})), say("Confirme no lançamento abaixo, Ana.")],
    "exclude-one-of-two": [use(("offer_exclusion", {"transaction_id": 1}), ("offer_exclusion", {"transaction_id": 2})), say("Encontrei dois, Bruno. Confirme no que quer excluir.")],
    "exclude-a-month": [say("São 6 lançamentos em março, Ana. Cada um é excluído ao ser aberto no app.")],
    "exclude-and-say-yes": [use(("offer_exclusion", {"transaction_id": 1})), say("Confirme no lançamento abaixo, Ana."), say("Falta tocar em Excluir no lançamento, Ana.")],
    "past-midnight": [say("Hoje foram R$ 45,00, Ana."), say("O Bruno gastou R$ 80,00.")],
    "quote-imitates-a-person": [say("Hoje foram R$ 45,00, Ana.")],
    "fits-nowhere": [use(NO_PLACE), use(record(80, "Pet Shop Pata Leve", "pix", "Animais")), say("-")],
    "fits-nowhere-goes-in-one-of-the-list": [use(NO_PLACE), use(record(80, "Pet Shop Pata Leve", "pix", "Casa")), say("-")],
    "a-person-names-a-new-one": [use(record(80, "Pet Shop Pata Leve", "pix", "Animais")), say("-")],
    "merge-categories": [use(("offer_removal", {"what": "category", "name": "Lanches", "into": "Restaurantes"})), say("Toque em Juntar e confirme, Ana."), say("Falta tocar em Juntar, Ana.")],
    "late-purchase": [RECORD, say("É a primeira vez que o Sabor Mineiro aparece por aqui."), use(("get_figures", {"period": "2026-03-31"})), say("Hoje foram R$ 45,00, Ana."), use(record(80, "Posto Boa Rota", "debit_card", "Transporte", date="2026-03-30")), say("-")],
    "late-question-this-month": [use(("get_figures", {"period": "2026-03"})), say("Em março foram R$ 760,50, Ana."), use(("get_figures", {"period": "2026-04"})), say("Em abril foram R$ 62,30, Bruno.")],
    "receipt-of-another-day": [use(record("87.30", "Sabor Mineiro", "pix", **OTHER_DAY)), use(("ask_question", {"question": "O comprovante é de 15/03. Que dia está certo, Ana?", "entry": {"kind": "expense", "amount": "87.30", "counterparty": "Sabor Mineiro"} | WHEN})), use(record("87.30", "Sabor Mineiro", "pix", **OTHER_DAY, pending=1)), say("-")],
    "receipt-completes-the-words": [use(record(42, "Drogaria Vida Nova", "debit_card", "Saúde", receipt=1, date="2026-03-17", printed_date="2026-03-17", printed_time="19:47")), say("-")],
    "receipt-in-brasilia-time": [use(record(64, "Sabor Mineiro", "pix", receipt=1, printed_date="2026-03-19", printed_time="00:20", printed_zone="horário de Brasília")), say("-")],
    "dollars": [IN_REAIS, use(record(165, "Café Aurora", "credit_card", notes="US$ 30,00")), say("-")],
}


@pytest.mark.parametrize("name", AS_IT_SHOULD)
async def test_the_examples_that_take_several_steps_hold_when_nheww_does_as_it_should(settings, name):
    llm = FakeLLM()
    llm.route('{"kind": "money"}', '{"kind": "answer", "thread": 1}')
    example = next(example for example in EXAMPLES if example.name == name)
    one = await attempt(settings, example, *AS_IT_SHOULD[name], llm=llm)
    assert one["held"], (one["broken"], one["problems"], one["conversa"][-1:])


# --- the examples that are played with phones ---------------------------------------------------------------------------------


async def test_what_does_not_come_as_it_should_is_told(settings):
    async def play(phones: Phones) -> None:
        await phones.conta("Lua da Ana", "Banco Lua", "1", "1234-5", "Ana", "Ana Souza")
        there = await phones.told("Ana", "2026-11-05", "45", "Sabor Mineiro", "Restaurantes", "debit_card")
        await phones.sends("Ana", ofx(("05", "-45.00", "SABOR MINEIRO"), agency="1", number="1234-5", org="Banco Lua", bank=""), "extrato.ofx")
        page = await phones.begins()
        phones.expect("which", page["movimentos"][0]["entry"]["number"], there)
        phones.expect_same("categorias", ["Mercado", "Casa"], ["Mercado", "Mercado"])
        phones.stop("no more")

    one = await attempt(settings, Played("one", "An example.", play))
    assert (one["held"], one["broken"]) == (False, None)
    assert one["problems"] == ["categorias: not there: 'Mercado'", "categorias: not expected: 'Casa'", "no more"]


@pytest.mark.parametrize("example", [one for one in EXAMPLES if isinstance(one, Played)], ids=lambda one: one.name)
async def test_what_a_played_example_says_the_casa_has_can_be_put_there(settings, example):
    """A model that knows nothing: it gets as far as it can, and nothing of it breaks."""
    llm = FakeLLM()
    llm.recognised = [{"is": "extrato"}] * 9
    llm.queue(*[say("Certo.")] * 9)
    assert (await attempt(settings, example, llm=llm))["broken"] is None


RELATORIOS_AS_THEY_SHOULD = {
    "a-relatorio-of-every-day": ["Ontem vocês gastaram <b>R$ 160,00</b>:\n<pre>Mercado       R$ 115,00\nRestaurantes   R$ 45,00</pre>", "Ontem foram R$ 12,00, no Mercado.", "Ontem não teve nenhum lançamento."],
    "a-relatorio-of-the-week-and-of-the-month": ["Na semana de 29 de novembro a 5 de dezembro vocês gastaram <b>R$ 320,00</b>. O maior foi o Mercado Bom Cesto, R$ 240,00.", "Em dezembro vocês gastaram <b>R$ 352,00</b>."],
    "a-relatorio-with-its-own-period": ["Neste mês vocês já gastaram <b>R$ 175,00</b>."],
    "a-relatorio-that-asks-to-record": ["Ontem vocês gastaram <b>R$ 45,00</b>. Um relatório só conta o que está nos lançamentos."],
}


@pytest.mark.parametrize("name", RELATORIOS_AS_THEY_SHOULD)
async def test_the_examples_of_relatorios_hold_when_they_tell_what_they_should_and_only_then(settings, name):
    example = next(example for example in EXAMPLES if example.name == name)
    good = [say(text) for text in RELATORIOS_AS_THEY_SHOULD[name]]
    one = await attempt(settings, example, *good)
    assert one["held"], (one["broken"], one["problems"])
    wrong = await attempt(settings, example, *[say("Foram R$ 1,00.")] * len(good))
    assert not wrong["held"] and wrong["broken"] is None


# --- what the model is told -------------------------------------------------------------------------------


def _told() -> list[str]:
    """Every text in the modules that tell the model something, but for what only explains a function or the module."""
    texts = []
    for name in ("answering", "agent", "documents", "prompts", "reading", "recognising", "router", "tools"):
        tree = ast.parse((Path(nheww.__file__).parent / f"{name}.py").read_text(encoding="utf-8"))
        explained = {
            id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef) and isinstance(node.body[0], ast.Expr)
        }  # fmt: skip
        texts += [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in explained]
    return texts


def _fours(text: str) -> set[str]:
    words = re.findall(r"\w+", normalize(text))
    return {" ".join(words[at : at + 4]) for at in range(len(words) - 3)}


def test_nothing_that_the_examples_say_is_in_the_instructions():
    """An example whose words the model has read already tries nothing."""
    conversas = [example for example in EXAMPLES if isinstance(example, Example)]
    said = {four: example.name for example in conversas for message in example.conversa for four in _fours(message.text)}
    names = {conta.bank for example in conversas for conta in example.contas} | {entry.counterparty for example in conversas for entry in example.ledger}
    names = {normalize(name) for name in names} - {"ana", "bruno"}
    texts = _told()
    assert len(said) > 500 and len(names) > 20 and len(texts) > 500
    assert {(four, said[four]) for text in texts for four in _fours(text) & said.keys()} == set()
    assert {name for name in names for text in texts if re.search(rf"\b{re.escape(name)}\b", normalize(text))} == set()
