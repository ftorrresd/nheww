"""The router alone: which thread a message belongs to, and when the model is asked."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from nheww.llm import OutOfCredits
from nheww.models import Attachment, Inbound
from nheww.router import INSTRUCTIONS, Route, Router
from tests.helpers import ANA


def message(body: str = "", **extra) -> Inbound:
    return Inbound(chat_id=111, sender=ANA, message_id=50, text=body, **extra)


@pytest.fixture
def router(store, llm) -> Router:
    return Router(store, llm)


async def waiting_thread(store, user, subject: str, question: str, options=(), tg_id: int | None = None) -> int:
    """A thread in which nheww asked `question` and waits ten minutes for the answer."""
    thread = await store.create_thread(user.id, user.chat_id)
    await store.add_message(thread_id=thread, chat_id=user.chat_id, direction="in", kind="text", user_id=user.id, text=subject)
    asked = await store.add_message(
        thread_id=thread, chat_id=user.chat_id, direction="out", kind="question", tg_message_id=tg_id, text=question
    )
    await store.attach_question_message(await store.add_question(thread, None, question, list(options)), asked)
    await store.wait_on_thread(thread, datetime.now(UTC) + timedelta(minutes=10))
    return thread


async def test_with_no_thread_waiting_a_message_is_new_and_the_model_is_not_asked(router, llm, ana):
    route = await router.route(ana, message("gastei 20 no mercado"), datetime.now(UTC))
    assert route == Route(None, "no-waiting-thread") and route.flag == "new"
    assert llm.routed == []


async def test_the_model_chooses_among_the_threads_that_wait(router, store, llm, ana):
    lunch = await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?", ["Pix", "Cartão"])
    market = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")

    llm.route(f'{{"thread": {market}}}')
    route = await router.route(ana, message("250"), datetime.now(UTC))
    assert (route.thread_id, route.by, route.flag) == (market, "model", "continuation")
    assert (route.prompt_tokens, route.completion_tokens) == (50, 5)

    # The model saw each waiting thread with how it started and what is pending, and the message.
    [asked] = llm.routed
    assert asked == (
        "Conversations waiting:\n"
        f'[{lunch}] started with: "paguei 45 no almoço"; nheww is waiting for: "Pix ou cartão?" (options: Pix | Cartão)\n'
        f'[{market}] started with: "fui no mercado"; nheww is waiting for: "Qual foi o valor?"\n\n'
        'New message: "250"'
    )
    # DeepSeek's JSON mode needs the word in the instructions.
    assert "JSON" in INSTRUCTIONS

    llm.route('{"thread": null}')
    assert (await router.route(ana, message("gastei 30 de uber"), datetime.now(UTC))).thread_id is None
    # The number may come back as text, or wrapped in other words.
    llm.route(f'Resposta: {{"thread": "{lunch}"}}')
    assert (await router.route(ana, message("pix"), datetime.now(UTC))).thread_id == lunch


async def test_attachments_are_described_to_the_model(router, store, llm, ana):
    await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    llm.route('{"thread": null}', '{"thread": null}')
    await router.route(ana, message("", attachments=[Attachment("image", "f1", "u1")]), datetime.now(UTC))
    assert llm.routed[0].endswith("New message: (no text) with image")
    receipt = message("o comprovante", attachments=[Attachment("pdf", "f2", "u2"), Attachment("image", "f3", "u3")])
    await router.route(ana, receipt, datetime.now(UTC))
    assert llm.routed[1].endswith('New message: "o comprovante" with pdf, image')


@pytest.mark.parametrize("answer", ["não sei", '{"thread": 999}', '{"conversation": 1}', '{"thread": true}', "{nope"])
async def test_an_unusable_answer_falls_back_to_the_latest_waiting_thread(router, store, llm, ana, answer):
    await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?")
    latest = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    llm.route(answer)
    route = await router.route(ana, message("250"), datetime.now(UTC))
    assert (route.thread_id, route.by) == (latest, "fallback")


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
    lunch = await waiting_thread(store, ana, "paguei 45 no almoço", "Pix ou cartão?", tg_id=900)
    market = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?", tg_id=901)

    # To the question of a thread that waits: that thread, though another one waits too and
    # "250" alone would look like the answer to the other.
    assert await router.route(ana, message("250", reply_to_message_id=900), now) == Route(lunch, "reply")
    assert await router.route(ana, message("250", reply_to_message_id=901), now) == Route(market, "reply")
    # To any other message of a waiting thread as well: her own first message, or a notice
    # kept with the thread.
    await store.add_message(thread_id=market, chat_id=111, direction="in", kind="text", tg_message_id=40, user_id=ana.id, text="era 250")
    await store.add_message(thread_id=market, chat_id=111, direction="out", kind="notice", tg_message_id=902, text="⚠️ Aviso sobre o assunto 2.")
    assert (await router.route(ana, message("na verdade 260", reply_to_message_id=40), now)).thread_id == market
    assert (await router.route(ana, message("260", reply_to_message_id=902), now)).thread_id == market

    # To a message that is in no waiting thread (a notice about someone's entry, a report, a
    # message from before): a new subject, although two threads are waiting. She pointed
    # elsewhere, so it is not about them.
    elsewhere = message("esse foi no crédito", reply_to_message_id=7777, quoted="Bruno\n✅ Lançamento #7 registrado")
    route = await router.route(ana, elsewhere, now)
    assert route == Route(None, "reply-elsewhere") and route.flag == "new"

    # Once a thread is cleared, a reply to its message is a new subject too.
    await store.clear_thread(lunch)
    assert await router.route(ana, message("pix", reply_to_message_id=900), now) == Route(None, "reply-elsewhere")
    # None of this asked the model.
    assert llm.routed == []


async def test_a_reply_cannot_reach_another_persons_thread(router, store, llm, ana, bruno):
    await waiting_thread(store, bruno, "paguei a luz", "Qual foi o valor?", tg_id=900)
    # Message 900 exists in Bruno's chat; in Ana's chat that number is some other message.
    route = await router.route(ana, message("250", reply_to_message_id=900), datetime.now(UTC))
    assert route == Route(None, "reply-elsewhere") and llm.routed == []


async def test_only_the_persons_own_waiting_threads_are_candidates(router, store, llm, ana, bruno, db):
    now = datetime.now(UTC)
    mine = await waiting_thread(store, ana, "fui no mercado", "Qual foi o valor?")
    await waiting_thread(store, bruno, "paguei a luz", "Qual foi o valor?")
    cleared = await waiting_thread(store, ana, "gasolina", "Qual foi o valor?")
    await store.clear_thread(cleared)
    over = await waiting_thread(store, ana, "farmácia", "Qual foi o valor?")
    await store.wait_on_thread(over, now - timedelta(seconds=1))  # its ten minutes are over
    being_authorized = await waiting_thread(store, ana, "apaga o 3", "?")
    await store.add_authorization(being_authorized, ana.id, [{"tool": "forget"}], now + timedelta(minutes=10))

    llm.route(f'{{"thread": {mine}}}')
    await router.route(ana, message("250"), now)
    assert [line[:3] for line in llm.routed[0].splitlines() if line.startswith("[")] == [f"[{mine}]"]

    # A message is routed as of when it arrived: one sent before the time ran out still finds
    # its thread, however long it waited in the queue.
    llm.route(f'{{"thread": {over}}}')
    route = await router.route(ana, message("80"), now - timedelta(minutes=1))
    assert route.thread_id == over

    # Bruno has one thread waiting, and it is his own.
    llm.route('{"thread": null}')
    await router.route(bruno, message("oi"), now)
    assert "paguei a luz" in llm.routed[-1] and "fui no mercado" not in llm.routed[-1]
