"""The router: every message is flagged as a new thread or as the continuation of one.

A person can have several subjects going at once (three receipts sent in a row, each with a
question pending). The model never sees them together: its context is one thread. So before
anything else a message is assigned to a thread, and only threads nheww is still waiting on
can be continued. Cleared and expired threads are never chosen.

Rules decide when they can; the model is asked only when the person has threads waiting and
the message does not say which one it belongs to. A reply always says it: the person
pointed at a message, so the reply goes where that message is. If it is in a thread still
waiting, the reply continues that thread; if it is anywhere else (a closed
thread, an entry someone else recorded), the reply is a new subject about the quoted message.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime

from .llm import LLM, OutOfCredits
from .models import Inbound, User
from .store import Store
from .text import quoted

log = logging.getLogger(__name__)

INSTRUCTIONS = """\
You route messages for nheww, a household finance assistant that talks to people in Brazilian \
Portuguese. A person has sent a new message. Below are the conversations in which nheww is \
still waiting for something from this person. Decide whether the new message continues one of \
them or starts a new subject.

It continues a conversation when it answers the pending question of that conversation, or \
corrects or adds to what that conversation is about. It starts a new subject when it reports \
another expense or income, asks something else, or has no connection to any of them. A short \
message that only makes sense as an answer ("pix", "250", "sim", "foi ontem") continues the \
conversation whose question it answers.

Answer with a JSON object and nothing else: {"thread": <number of the conversation>} to \
continue one, or {"thread": null} for a new subject."""


@dataclass(frozen=True)
class Route:
    thread_id: int | None  # None = start a new thread
    # What decided: reply (to a waiting thread), reply-elsewhere, no-waiting-thread, model, fallback
    by: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def flag(self) -> str:
        return "continuation" if self.thread_id is not None else "new"


def _describe(ev: Inbound) -> str:
    parts = [quoted(ev.text) if ev.text else "(no text)"]
    if ev.attachments:
        parts.append("with " + ", ".join(a.kind for a in ev.attachments))
    return " ".join(parts)


def _parse(answer: str, candidates: set[int]) -> int | None:
    """The thread the model chose. Raises ValueError when the answer is not usable."""
    found = re.search(r"\{.*\}", answer, re.DOTALL)
    if found is None:
        raise ValueError("no JSON object in the answer")
    choice = json.loads(found.group(0)).get("thread", "missing")
    if choice is None:
        return None
    if isinstance(choice, bool) or not isinstance(choice, int | str):
        raise ValueError(f"unusable thread: {choice!r}")
    number = int(choice)
    if number not in candidates:
        raise ValueError(f"thread {number} is not one of the candidates")
    return number


class Router:
    def __init__(self, store: Store, llm: LLM) -> None:
        self.store = store
        self.llm = llm

    async def route(self, user: User, ev: Inbound, now: datetime) -> Route:
        """Which thread does this message belong to? Raises OutOfCredits (the message waits)."""
        if ev.reply_to is not None:
            # A reply names where it belongs, and no guess is better than that. To a message of
            # a thread nheww is still waiting on: that thread, whatever else is waiting. To
            # anything else: a new subject, which carries the quoted message with it. Even with
            # other threads waiting, it is not about them: the person pointed elsewhere.
            replied = await self.store.waiting_thread_of(ev.reply_to, user.id, now)
            return Route(replied, "reply" if replied is not None else "reply-elsewhere")
        waiting = await self.store.waiting_threads(user.id, now)
        if not waiting:
            return Route(None, "no-waiting-thread")

        listing = "\n".join(
            f"[{t['id']}] started with: "
            + (quoted(t["subject"][:300]) if t["subject"] else "(an attachment)")
            + "; nheww is waiting for: "
            + (quoted(t["question"]) if t["question"] else "an answer")
            + (f" (options: {' | '.join(map(quoted, t['options']))})" if t["options"] else "")
            for t in waiting
        )
        content = f"Conversations waiting:\n{listing}\n\nNew message: {_describe(ev)}"
        try:
            turn = await self.llm.classify(INSTRUCTIONS, content)
            chosen = _parse(turn.content, {t["id"] for t in waiting})
        except OutOfCredits:
            raise
        except Exception as exc:
            # No usable answer. A wrong "continuation" costs little (the agent sees the thread
            # and treats an unrelated message as a new subject); a wrong "new" loses the
            # question the message was answering. So: the thread waited on most recently.
            log.warning("router gave no usable answer (%s); continuing the latest thread", exc)
            return Route(waiting[-1]["id"], "fallback")
        return Route(chosen, "model", turn.prompt_tokens, turn.completion_tokens)
