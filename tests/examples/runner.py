"""Runs examples: several conversas at the same time, each in a casa of its own, until all are done
or the provider says that nothing more will be answered."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from openai import AuthenticationError, PermissionDeniedError

from nheww.config import Settings
from nheww.formats import FORMATS
from nheww.llm import LLM, OutOfCredits, Turn
from tests.examples.casa import Casa
from tests.examples.checks import describe_expected, describe_seen, judge, tone
from tests.examples.example import Example, Message

NO_CREDITS = "The model has no credits left: add some and run it again."
REFUSED = "The provider refused the key in DEEPSEEK_API_KEY."


class Stop:
    """Why nothing more is to be asked of the model, once something said so."""

    def __init__(self) -> None:
        self.reason: str | None = None


class Metered:
    """The model, for one conversa: what it used is counted, and what fails is noted, because the
    engine turns a failure into a message to the person. Reading a file is not asked of it: the
    file is the text already."""

    def __init__(self, llm: LLM, stop: Stop) -> None:
        self.llm, self.stop = llm, stop
        self.calls = self.read = self.cached = self.written = 0
        self.failure: str | None = None
        self.used: list[str] = []  # the tools called for the message at hand

    async def _ask(self, call: Callable[[], Any]) -> Turn:
        if self.stop.reason:
            raise OutOfCredits(self.stop.reason)
        try:
            turn = await call()
        except OutOfCredits:
            self.stop.reason = self.stop.reason or NO_CREDITS
            raise
        except (AuthenticationError, PermissionDeniedError):
            self.stop.reason = self.stop.reason or REFUSED
            raise
        except Exception as exc:
            # Its name only: what a provider writes in an error may quote the key.
            self.failure = type(exc).__name__
            raise
        self.calls += 1
        self.read += turn.prompt_tokens
        self.cached += turn.cached_tokens
        self.written += turn.completion_tokens
        self.used += [f"{call.name} {call.arguments}" for call in turn.tool_calls]
        return turn

    async def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn:
        return await self._ask(lambda: self.llm.chat(messages, tools))

    async def classify(self, instructions: str, content: str) -> Turn:
        return await self._ask(lambda: self.llm.classify(instructions, content))

    async def read_image(self, pieces: list[bytes], instructions: str, *, whole: bool = False) -> str:
        return b"".join(pieces).decode()

    async def transcribe(self, audio: bytes) -> str:
        return audio.decode()


async def run(
    examples: Sequence[Example],
    settings: Settings,
    llm: LLM,
    *,
    times: int = 1,
    jobs: int = 8,
    done: Callable[[Example, dict[str, Any]], None] = lambda example, attempt: None,
) -> dict[str, Any]:
    """Run each example `times` times, `jobs` conversas at once. `done` hears of each as it ends.
    -> what is kept of the run (results.py). When the credits end or the key is refused, `stopped`
    says why, and only the conversas that had ended are in it."""
    stop = Stop()
    slots = asyncio.Semaphore(jobs)
    found: dict[str, list[dict[str, Any]]] = {example.name: [] for example in examples}
    started, clock = datetime.now().astimezone(), time.monotonic()

    async def one(example: Example) -> None:
        async with slots:
            attempt = None if stop.reason else await _attempt(example, settings, llm, stop)
        if attempt is not None:
            found[example.name].append(attempt)
            done(example, attempt)

    async with asyncio.TaskGroup() as group:
        for _ in range(times):  # the whole set, then again: a stop leaves some of each
            for example in examples:
                group.create_task(one(example))
    return {
        "at": started.isoformat(timespec="seconds"),
        "model": settings.agent_model,
        "reasoning_effort": settings.reasoning_effort,
        "times": times,
        "seconds": round(time.monotonic() - clock, 1),
        "complete": stop.reason is None,
        "stopped": stop.reason,
        "examples": {
            example.name: {"known": example.known, "attempts": found[example.name]}
            for example in examples
        },
    }


async def _attempt(
    example: Example, settings: Settings, llm: LLM, stop: Stop
) -> dict[str, Any] | None:
    """One conversa, up to its first message that did not go as expected. None when the model
    stopped answering for good before the end of it."""
    model, clock = Metered(llm, stop), time.monotonic()
    conversa: list[dict[str, Any]] = []
    problems: list[str] = []
    broken: str | None = None
    try:
        async with Casa.of(example, settings, model) as casa:
            for message in example.conversa:
                model.used = []
                seen = await casa.send(message)
                if stop.reason:
                    return None
                if model.failure:
                    broken = f"the provider failed: {model.failure}"
                    break
                wrong = judge(message.expected, seen)
                problems += [*wrong, *tone(seen, message.expected)]
                conversa.append(
                    {
                        "from": message.sender.name,
                        "said": _said(message),
                        "expected": describe_expected(message.expected, seen),
                        "happened": describe_seen(seen),
                        "tools": model.used,
                        "reply": seen.replies,
                    }
                )
                if wrong:
                    break  # what follows was written for another course of the conversa
    except Exception as exc:
        broken = f"the runner failed: {exc!r}"
    return {
        "held": not problems and broken is None,
        "broken": broken,
        "problems": problems,
        "conversa": conversa,
        "calls": model.calls,
        "read": model.read,
        "cached": model.cached,
        "written": model.written,
        "seconds": round(time.monotonic() - clock, 1),
    }


def _said(message: Message) -> str:
    kinds = {"image": "photo", "voice": "audio"}
    files = [
        f"[{FORMATS[file.format].model}]" if file.format else f"[{kinds[file.kind]}: {file.data.decode()}]"
        for file in message.files
    ]
    return " ".join(filter(None, [message.text, *files]))
