"""The agent loop: the model reads the context, calls tools until it is done, then answers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .llm import LLM
from .tools import Toolbox


@dataclass
class AgentResult:
    text: str
    steps: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    exhausted: bool = False  # stopped by the step limit before giving a final answer
    asked: bool = False  # stopped at a question, which was all the run did


# What the model writes when it has nothing to say (prompts.py), however it draws the hyphen. Asked
# for an empty reply, it always found something to say. Sometimes a remark follows all the same.
NOTHING = re.compile(r"\s*[-–—]\s*(?:\n|$)")


async def run_agent(
    llm: LLM,
    system: str,
    context: str,
    toolbox: Toolbox,
    *,
    max_steps: int,
) -> AgentResult:
    """One self-contained run. Nothing is carried between runs except what is in the database."""
    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": context},
    ]
    tools = toolbox.schemas
    result = AgentResult(text="")
    for _ in range(max_steps):
        turn = await llm.chat(messages, tools)
        result.steps += 1
        result.prompt_tokens += turn.prompt_tokens
        result.completion_tokens += turn.completion_tokens
        messages.append(turn.message)
        if not turn.tool_calls:
            nothing = NOTHING.match(turn.content)
            result.text = turn.content[nothing.end() :].lstrip() if nothing else turn.content
            return result
        # Every call gets its result, in order, before the model is asked again.
        for call in turn.tool_calls:
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": await toolbox.call(call.name, call.arguments),
                }
            )
        if toolbox.run.quiet:
            return result
        if toolbox.only_asked:
            # A question is all the run did: it is the whole message. The model is not asked
            # for a reply to go with it.
            result.asked = True
            return result
    result.exhausted = True
    return result
