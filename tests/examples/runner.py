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
from tests.examples.by_phone import NotAsExpected, Phones, Played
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
    engine turns a failure into a message to the person. Reading a file is not asked of it, where the
    file is the text already: it `sees` where it is a real one."""

    def __init__(self, llm: LLM, stop: Stop, *, sees: bool = False) -> None:
        self.llm, self.stop, self.sees = llm, stop, sees
        self.calls = self.read = self.cached = self.written = 0
        self.failure: str | None = None
        self.used: list[str] = []  # the tools called for the message at hand
        self.turns: list[dict[str, Any]] = []  # each answer: for what, how long it took and what it cost

    def told(self) -> list[str]:
        """What was called since this was last asked."""
        used, self.used = self.used, []
        return used

    async def _ask(self, call: Callable[[], Any], what: str) -> Turn:
        if self.stop.reason:
            raise OutOfCredits(self.stop.reason)
        clock = time.monotonic()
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
        self.turns.append(
            {
                "for": what,
                "seconds": round(time.monotonic() - clock, 1),
                "read": turn.prompt_tokens,
                "cached": turn.cached_tokens,
                "written": turn.completion_tokens,
            }
        )
        return turn

    async def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, hard: bool = False, patient: bool = False) -> Turn:
        what = tools[0]["function"]["name"] if len(tools) == 1 else "a run"
        again = " again" if any(one["role"] == "tool" for one in messages) and len(tools) == 1 else ""
        thinks = {name: True for name, so in (("hard", hard), ("patient", patient)) if so}
        return await self._ask(lambda: self.llm.chat(messages, tools, **thinks), f"{what}{again}{', hard' if hard else ''}")

    async def classify(self, instructions: str, content: str) -> Turn:
        return await self._ask(lambda: self.llm.classify(instructions, content), "classify")

    async def read_image(self, pieces: list[bytes], instructions: str, *, whole: bool = False) -> str:
        if self.sees:
            return await self.llm.read_image(pieces, instructions, whole=whole)
        return b"".join(pieces).decode()

    async def transcribe(self, audio: bytes) -> str:
        return audio.decode()


async def run(
    examples: Sequence[Example | Played],
    settings: Settings,
    llm: LLM,
    *,
    times: int = 1,
    jobs: int = 8,
    done: Callable[[Example | Played, dict[str, Any]], None] = lambda example, attempt: None,
) -> dict[str, Any]:
    """Run each example `times` times, `jobs` conversas at once. `done` hears of each as it ends.
    -> what is kept of the run (results.py). When the credits end or the key is refused, `stopped`
    says why, and only the conversas that had ended are in it."""
    stop = Stop()
    slots = asyncio.Semaphore(jobs)
    found: dict[str, list[dict[str, Any]]] = {example.name: [] for example in examples}
    started, clock = datetime.now().astimezone(), time.monotonic()

    async def one(example: Example | Played) -> None:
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
    example: Example | Played, settings: Settings, llm: LLM, stop: Stop
) -> dict[str, Any] | None:
    """One conversa, up to its first message that did not go as expected. None when the model
    stopped answering for good before the end of it."""
    if isinstance(example, Played):
        return await _played(example, llm, stop)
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
    return _came_to(model, clock, broken, problems, conversa)


async def _played(example: Played, llm: LLM, stop: Stop) -> dict[str, Any] | None:
    """The same for an example that is played with phones."""
    model, clock = Metered(llm, stop, sees=True), time.monotonic()
    phones, broken = None, None
    try:
        async with Phones.of(example, model, model.told) as phones:
            await example.play(phones)
    except NotAsExpected:
        pass  # it is among the problems
    except Exception as exc:
        broken = f"the runner failed: {exc!r}"
    if stop.reason:
        return None
    if model.failure:
        broken = f"the provider failed: {model.failure}"
    problems, steps = (phones.problems, phones.steps) if phones else ([], [])
    return _came_to(model, clock, broken, problems, steps) | {"turns": model.turns}


def _came_to(
    model: Metered, clock: float, broken: str | None, problems: list[str], conversa: list[dict[str, Any]]
) -> dict[str, Any]:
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
