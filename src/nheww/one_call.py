"""A question to the model that is answered with one call of one tool, which nothing else has. The program checks all of the
answer: when something in it cannot be, the model is told what, and says it again."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from .llm import LLM
from .tools import Args, schema_of

TRIES = 3  # answers to one question


@dataclass
class Spent:
    """What it cost, also when the model's client raises something."""

    steps: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    refused: int = 0  # answers with something wrong in them


async def one_call[A: Args, T](
    llm: LLM,
    instructions: str,
    context: str,
    asked: type[A],
    name: str,
    check: Callable[[A], tuple[T, str]],
    spent: Spent,
    *,
    hard: bool = False,
) -> tuple[T | None, bool]:
    """`check` gives what the answer comes to, and what is wrong in it, "" when nothing is. -> what the last answer came to (None:
    nothing that can be read), and whether all of it was right."""
    tool = {
        "type": "function",
        "function": {
            "name": name,
            "description": inspect.cleandoc(asked.__doc__ or ""),
            "parameters": schema_of(asked),
        },
    }
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": context},
    ]
    came: T | None = None
    for _ in range(TRIES):
        turn = await llm.chat(messages, [tool], hard=hard)
        spent.steps += 1
        spent.prompt_tokens += turn.prompt_tokens
        spent.completion_tokens += turn.completion_tokens
        messages.append(turn.message)
        if len(turn.tool_calls) != 1 or turn.tool_calls[0].name != name:
            wrong = f"Call {name}, once, with everything in that one call."
        else:
            try:
                came, wrong = check(asked.model_validate_json(turn.tool_calls[0].arguments or "{}"))
            except ValidationError as exc:
                listed = "; ".join(
                    f"{'.'.join(map(str, one['loc'])) or 'arguments'}: {one['msg']}"
                    for one in exc.errors()[:10]
                )
                wrong = f"Invalid arguments: {listed}."
        if not wrong:
            return came, True
        spent.refused += 1
        said = f"Nothing was taken. {wrong} Put this right, and call again with everything."
        # Every call gets its result.
        messages += [
            {"role": "tool", "tool_call_id": call.id, "content": said} for call in turn.tool_calls
        ] or [{"role": "user", "content": said}]
    return came, False
