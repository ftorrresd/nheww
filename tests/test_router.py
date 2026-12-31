"""The first step alone: what nheww acts on, which thread a message belongs to, and when the model is
asked."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from nheww.llm import OutOfCredits
from nheww.models import Attachment, Inbound
from nheww.router import INSTRUCTIONS, Route, Router
from tests.helpers import ANA


def message(body: str = "", **extra) -> Inbound:
    return Inbound(ANA.id, key="50", text=body, **extra)


class Asked:
    """The router, asked about a message that has just taken its place in the conversa."""

    def __init__(self, store, llm) -> None:
        self.store, self.router = store, Router(store, llm)

    async def route(self, user, ev: Inbound, now: datetime) -> Route:
        place = await self.store.add_message(kind="text", direction="in", user_id=user.id, text=ev.text, reply_to=ev.reply_to)
        return await self.router.route(user, ev, place, now)


@pytest.fixture
def router(store, llm) -> Asked:
    return Asked(store, llm)


async def waiting_thread(store, user, subject: str, question: str, options=()) -> int:
    """A thread in which nheww asked `question` and waits ten minutes for the answer."""
    thread = await store.create_thread(user.id)
    await store.add_message(thread_id=thread, direction="in", kind="text", user_id=user.id, text=subject)
    await store.add_question(thread, question, list(options), user_id=user.id)
    await store.wait_on_thread(thread, datetime.now(UTC) + timedelta(minutes=10))
    return thread


async def lunch(store, user) -> int:
    """A lançamento of theirs. -> its number."""
    category, _, _ = await store.resolve_category("Restaurantes", None)
    now = datetime.now(UTC)
    entry = await store.insert_transaction(
        kind="expense", amount=45, currency="BRL", occurred_at=now, description="Almoço", counterparty="Sabor Mineiro",
        method="pix", user_id=user.id, category_ids=[category], installments=None, notes=None, created_by=user.id,
    )
    return entry["id"]


async def question_of(store, thread: int) -> int:
    """The place in the conversa of the question a thread waits on."""
    return (await store.open_questions(thread))[0]["message_id"]


# --- is it for nheww? -----------------------------------------------------------------------------


@pytest.mark.parametrize("body", [
    "@nheww quanto gastamos?", "quanto gastamos @nheww", "Oi, @NHEWW.", "nheww, quanto gastamos?", "Nheww: anota 45 de pão",
    "oi nheww", "bom dia, nheww!", "quanto gastamos este mês, nheww?", "🙂 nheww!",
])
async def test_called_by_its_name_it_answers_and_no_model_is_asked(router, llm, ana, body):
    route = await router.route(ana, message(body), datetime.now(UTC))
    assert route == Route(None, "called") and route.flag == "new" and llm.routed == []


@pytest.mark.parametrize("body", ["o nheww é lento", "escreve para ana@nheww.example", "@nhewwzinho", "será que o nheww entende isso?"])
async def test_its_name_inside_a_sentence_is_for_the_model_to_tell(router, llm, ana, body):
    llm.route('{"kind": "talk"}')
    assert (await router.route(ana, message(body), datetime.now(UTC))).quiet and len(llm.routed) == 1


@pytest.mark.parametrize(("kind", "quiet"), [("money", False), ("unsure", False), ("request", False), ("answer", False), ("talk", True)])
async def test_only_talk_is_left_alone(router, llm, ana, kind, quiet):
    llm.route(f'{{"kind": "{kind}"}}')
    assert await router.route(ana, message("o encanador cobra 200"), datetime.now(UTC)) == Route(None, "model", quiet, 50, 5)
    assert "JSON" in INSTRUCTIONS  # DeepSeek's JSON mode needs the word in the instructions


@pytest.mark.parametrize("answer", ["não sei", '{"kind": "gasto"}', '{"thread": null}', "[]", '["talk"]', "{nope", '{"kind": ["talk"]}', RuntimeError("timeout")])
async def test_an_unusable_answer_or_a_provider_that_fails_never_silences_a_message(router, llm, ana, answer):
    llm.route(answer)
    route = await router.route(ana, message("paguei 45 no almoço"), datetime.now(UTC))
    assert (route.thread_id, route.by, route.quiet) == (None, "fallback", False)


async def test_a_lone_emoji_is_left_alone_unless_nheww_asked_something(router, store, llm, ana):
    now = datetime.now(UTC)
    for body in ("👍", "❤️❤️", "?!", "🤷🏽‍♀️"):
        assert await router.route(ana, message(body), now) == Route(None, "no-words", quiet=True)
    assert llm.routed == []
    thread = await waiting_thread(store, ana, "café, 8 reais", "É outro café?")
    llm.route(f'{{"kind": "answer", "thread": {thread}}}')
    assert (await router.route(ana, message("👍"), now)).thread_id == thread


async def test_the_model_sees_what_was_said_before_and_nothing_after(router, store, llm, ana, bruno):
    at = datetime(2026, 12, 2, 18, 30, tzinfo=UTC)
    store.db.clock = lambda: at
    for person, body in [(ana, f"conversa {n}") for n in range(9)] + [(bruno, "e o almoço, quanto deu?\n🍝")]:
        await store.add_message(kind="text", direction="in", user_id=person.id, text=body)
    await store.add_message(kind="notice", text="✅ Categoria Lanches renomeada para Padaria")
    hers = await store.add_message(kind="text", direction="in", user_id=ana.id, text="foi 45")
    await store.add_message(kind="text", direction="in", user_id=bruno.id, text="barato")
    llm.route('{"kind": "money"}')
    await router.router.route(ana, message("foi 45"), hers, at)
    [asked] = llm.routed
    lines = asked.splitlines()
    assert lines[0] == "Said before, oldest first:" and lines[1] == '- 02/12 15:30 Ana: "conversa 2"' and len(lines) == 11
    assert lines[8:] == ['- 02/12 15:30 Bruno: "e o almoço, quanto deu?\\n🍝"', "", 'New message, 02/12 15:30 Ana: "foi 45"']


async def test_a_long_message_is_read_whole_and_the_ones_before_it_cut(router, store, llm, ana, bruno):
    await store.add_message(kind="text", direction="in", user_id=bruno.id, text="a" * 5000)
    listed = "compras de hoje\n" + "\n".join(f"item {n}: 10" for n in range(500))
    llm.route('{"kind": "money"}')
    await router.route(ana, message(listed), datetime.now(UTC))
    assert "item 499: 10" in llm.routed[0] and "a" * 300 in llm.routed[0] and "a" * 301 not in llm.routed[0]


async def test_a_reply_to_another_person_is_classified_with_what_it_quotes(router, store, llm, ana, bruno):
    asked = await store.add_message(kind="text", direction="in", user_id=bruno.id, text="quanto deu o almoço?")
    llm.route('{"kind": "money"}')
    route = await router.route(ana, message("45", reply_to=asked), datetime.now(UTC))
    assert (route.by, route.quiet) == ("model", False)
    assert llm.routed[0].endswith('Ana: "45"\nIt is a reply to Bruno: "quanto deu o almoço?"')


async def test_a_reply_to_nheww_calls_it_and_one_to_a_lancamento_does_not(router, store, ana):
    answer = await store.add_message(kind="text", text="Foram R$ 45,00.")
    entry = await lunch(store, ana)
    line = await store.add_message(kind="entry", transaction_id=entry, done="registrado", user_id=ana.id)
    assert await router.router.calls(message("como assim?", reply_to=answer))
    # It is worked on, as anything said of a lançamento, but a "que caro" to the other needs no answer.
    assert not await router.router.calls(message("que caro", reply_to=line))
    assert await router.route(ana, message("que caro", reply_to=line), datetime.now(UTC)) == Route(None, "reply-elsewhere")


async def test_called_while_it_waits_the_model_only_says_which_thread(router, store, llm, ana):
    thread = await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?")
    llm.route(f'{{"kind": "answer", "thread": {thread}}}', '{"kind": "talk"}')
    assert (await router.route(ana, message("@nheww pix"), datetime.now(UTC))).thread_id == thread
    route = await router.route(ana, message("@nheww bom dia"), datetime.now(UTC))
    assert (route.thread_id, route.quiet) == (None, False)


# --- which thread? --------------------------------------------------------------------------------


async def test_the_model_chooses_among_the_threads_that_wait(router, store, llm, ana):
    lunch = await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?", ["Pix", "Cartão"])
    market = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")

    llm.route(f'{{"kind": "answer", "thread": {market}}}')
    route = await router.route(ana, message("250"), datetime.now(UTC))
    assert (route.thread_id, route.by, route.flag) == (market, "model", "continuation")
    assert (route.prompt_tokens, route.completion_tokens) == (50, 5)

    # The model saw each waiting thread with how it started and what is pending, and the message.
    [asked] = llm.routed
    assert re.sub(r"asked \d\d/\d\d \d\d:\d\d", "asked then", asked.split("\n\n")[0]) == (
        "Open questions of nheww:\n"
        f'[{lunch}] started with: "paguei 45 no almoço"; nheww is waiting for: "Pix ou cartão?" (options: "Pix" | "Cartão"); told by Ana, asked then\n'
        f'[{market}] started with: "fui no mercado"; nheww is waiting for: "Qual foi o valor?"; told by Ana, asked then'
    )
    assert asked.endswith('Ana: "250"')

    llm.route('{"kind": "money"}')
    assert (await router.route(ana, message("gastei 30 de uber"), datetime.now(UTC))).thread_id is None
    # The number may come back as text, or wrapped in other words.
    llm.route(f'Resposta: {{"kind": "answer", "thread": "{lunch}"}}')
    assert (await router.route(ana, message("pix"), datetime.now(UTC))).thread_id == lunch


async def test_attachments_are_described_to_the_model(router, store, llm, ana):
    await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    llm.route('{"kind": "money"}', '{"kind": "money"}')
    await router.route(ana, message("", attachments=[Attachment("image", "f1")]), datetime.now(UTC))
    assert llm.routed[0].endswith("Ana: (no text) with image")
    receipt = message("o comprovante", attachments=[Attachment("document", "f2", format="pdf"), Attachment("image", "f3")])
    await router.route(ana, receipt, datetime.now(UTC))
    assert llm.routed[1].endswith('Ana: "o comprovante" with PDF, image')


@pytest.mark.parametrize("answer", ["não sei", '{"kind": "answer", "thread": 999}', '{"kind": "answer"}', '{"kind": "answer", "thread": true}', "{nope"])
async def test_an_unusable_answer_falls_back_to_the_waiting_thread_when_there_is_only_one(router, store, llm, ana, answer):
    only = await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?")
    llm.route(answer, answer)
    route = await router.route(ana, message("250"), datetime.now(UTC))
    assert (route.thread_id, route.by) == (only, "fallback")
    # With two, either may be the wrong one: a run of its own can ask.
    await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    route = await router.route(ana, message("250"), datetime.now(UTC))
    assert (route.thread_id, route.by, route.quiet) == (None, "fallback", False)


async def test_a_failing_model_falls_back_but_missing_credits_do_not(router, store, llm, ana):
    thread = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    llm.route(RuntimeError("timeout"))
    assert (await router.route(ana, message("250"), datetime.now(UTC))).thread_id == thread
    # Without credits the message has to wait: guessing now would be followed by a run that fails.
    llm.route(OutOfCredits("insufficient balance"))
    with pytest.raises(OutOfCredits):
        await router.route(ana, message("250"), datetime.now(UTC))


async def test_a_reply_goes_where_the_message_it_answers_is(router, store, llm, ana, db):
    """A reply settles the question by itself, both ways, and the model is never asked."""
    now = datetime.now(UTC)
    lunch = await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?")
    market = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")

    of_lunch, of_market = await question_of(store, lunch), await question_of(store, market)

    # To the question of a thread that waits: that thread, though another one waits too and
    # "250" alone would look like the answer to the other.
    assert await router.route(ana, message("250", reply_to=of_lunch), now) == Route(lunch, "reply")
    assert await router.route(ana, message("250", reply_to=of_market), now) == Route(market, "reply")
    # To any other message of a waiting thread as well: her own first message, or a notice
    # kept with the thread.
    hers = await store.add_message(thread_id=market, direction="in", kind="text", user_id=ana.id, text="era 250")
    notice = await store.add_message(thread_id=market, kind="notice", text="⚠️ Aviso sobre o assunto 2.")
    assert (await router.route(ana, message("na verdade 260", reply_to=hers), now)).thread_id == market
    assert (await router.route(ana, message("260", reply_to=notice), now)).thread_id == market

    # To a message that is in no waiting thread (a notice about someone's entry, a
    # message from before): a new subject, although two threads are waiting. She pointed
    # elsewhere, so it is not about them.
    about_nothing = await store.add_message(kind="notice", text="✅ Categoria Lanches renomeada para Padaria")
    elsewhere = message("como assim?", reply_to=about_nothing)
    route = await router.route(ana, elsewhere, now)
    assert route == Route(None, "reply-elsewhere") and route.flag == "new"

    # Once a thread is cleared, a reply to its message is a new subject too.
    await store.clear_thread(lunch)
    assert await router.route(ana, message("pix", reply_to=of_lunch), now) == Route(None, "reply-elsewhere")
    # None of this asked the model.
    assert llm.routed == []


async def test_anyone_may_reply_to_a_question(router, store, llm, ana, bruno):
    his = await waiting_thread(store, bruno, "paguei a luz", "Qual foi o valor?")
    route = await router.route(ana, message("250", reply_to=await question_of(store, his)), datetime.now(UTC))
    assert route == Route(his, "reply") and llm.routed == []


async def test_the_threads_that_wait_are_candidates_whoever_writes(router, store, llm, ana, bruno, db):
    now = datetime.now(UTC)
    mine = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    his = await waiting_thread(store, bruno, "paguei a luz", "Qual foi o valor?")
    cleared = await waiting_thread(store, ana, "gasolina", "Qual foi o valor?")
    await store.clear_thread(cleared)
    over = await waiting_thread(store, ana, "farmácia", "Qual foi o valor?")
    await store.wait_on_thread(over, now - timedelta(seconds=1))  # its ten minutes are over

    llm.route(f'{{"kind": "answer", "thread": {mine}}}')
    await router.route(ana, message("250"), now)
    assert [line[:3] for line in llm.routed[0].splitlines() if line.startswith("[")] == [f"[{mine}]", f"[{his}]"]

    # A message is routed as of when it arrived: one sent before the time ran out still finds
    # its thread, however long it waited in the queue.
    llm.route(f'{{"kind": "answer", "thread": {over}}}')
    route = await router.route(ana, message("80"), now - timedelta(minutes=1))
    assert route.thread_id == over

    llm.route(f'{{"kind": "answer", "thread": {mine}}}')
    assert (await router.route(bruno, message("foi 250 no mercado"), now)).thread_id == mine
