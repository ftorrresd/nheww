"""The agent loop: the model reads the context, calls tools until it is done, then answers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .llm import LLM
from .text import normalize
from .tools import ASKS_NUMBERS, Toolbox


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

# What the model has written without having done it. The person believes it, so it is told once, and
# if it insists nobody is told what is not true. "✅" says that something was done; "confirme abaixo",
# that there is a button to press.
DONE = "✅"
# Seen with the real model: instead of a reply, what it thought about its instructions, in English.
ENGLISH = re.compile(r"\b(the|reply|entry|was|should|you|your|nothing|and)\b", re.IGNORECASE)
ALOUD = (
    "[From the system, not from the people] That was you thinking about your reply, and they would "
    'read it. Write only the reply itself, in Portuguese, or "-" when nothing is left to say.'
)
NOT_DONE = (
    "[From the system, not from the people] Nothing was saved in this turn, and your reply says "
    "that something was. If it should be, call the tool now. If not, write the reply again "
    "without saying that it was done."
)
BUTTON = re.compile(r"\bconfirm\w*\b[^.\n]*\babaixo\b|\babaixo\b[^.\n]*\bconfirm\w*", re.IGNORECASE)
NO_BUTTON = (
    "[From the system, not from the people] Your reply says that there is something to confirm "
    "below, and there is not: neither offer_exclusion, offer_removal nor save_fixo put a button there. If there should be, "
    "call it now. If not, write the reply again without that."
)
# The link to download lançamentos is made by the program (downloading.py). A name in the ledger may hold an
# address, and it is not to stand where people look for that link.
# Nor does the link stand above the reply, which comes first.
ADDRESS = re.compile(
    r"https?://|\bwww\.|#/|\bbaixar=|\b(?:link|baixar?|planilha|arquivo|aí)\b[^.\n]*\b(?:acima(?! d)|em cima)\b",
    re.IGNORECASE,
)
# And of one that is not there: "o link está abaixo", or the address of the list.
NO_DOWNLOAD = re.compile(
    r"\b(?:link|baixar?)\b[^.\n]*\babaixo\b|\babaixo\b[^.\n]*\b(?:link|baixar?)\b|#/|\bbaixar=",
    re.IGNORECASE,
)
NO_LINK = (
    "[From the system, not from the people] Your reply speaks of a link or gives an address. Only "
    "offer_download puts a link in the chat, with its words, and you write no address. If they want a "
    "file and it was not called, call it now. If it was, the link stands under your reply, with its words: write the reply again without it."
)
# What a reply asks for in its own words, where ask_question refuses it.
TELL_ME = re.compile(
    r"\bme (?:di[zg]|pass|mand|inform|envi|escrev)\w*|\bpreciso (?:d[aeo]s?|que)\b|\binforme\b"
)
NO_NUMBERS = (
    "[From the system, not from the people] Your reply asks for the agência, the number of an account or the digits of a "
    "card. They are never asked for in the chat: they are written in the form, which its line opens. Write the reply again without that."
)


def _asks_numbers(text: str) -> bool:
    said = re.split(r"[.;\n]", normalize(text))
    return any(TELL_ME.search(one) and ASKS_NUMBERS.search(one) for one in said)


def _untrue(text: str, toolbox: Toolbox, saved: bool) -> str | None:
    """What the model is told of a reply that says what did not happen, or that is none."""
    if len({word.lower() for word in ENGLISH.findall(text)}) > 2:
        return ALOUD
    if DONE in text and not (saved or toolbox.saved):
        return NOT_DONE
    if BUTTON.search(text) and not toolbox.offers:
        return NO_BUTTON
    if (ADDRESS if toolbox.downloads else NO_DOWNLOAD).search(text):
        return NO_LINK
    if _asks_numbers(text):
        return NO_NUMBERS
    return None


async def run_agent(
    llm: LLM,
    system: str,
    context: str,
    toolbox: Toolbox,
    *,
    max_steps: int,
    saved: bool = False,
) -> AgentResult:
    """One self-contained run. Nothing is carried between runs except what is in the database.
    `saved`: something was saved for this message before this run, which may tell of it."""
    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": context},
    ]
    tools = toolbox.schemas
    result, told = AgentResult(text=""), False
    for _ in range(max_steps):
        turn = await llm.chat(messages, tools)
        result.steps += 1
        result.prompt_tokens += turn.prompt_tokens
        result.completion_tokens += turn.completion_tokens
        messages.append(turn.message)
        if not turn.tool_calls:
            nothing = NOTHING.match(turn.content)
            text = turn.content[nothing.end() :].lstrip() if nothing else turn.content
            wrong = _untrue(text, toolbox, saved)
            if wrong is None:
                result.text = text
                return result
            if told:
                return result
            told = True
            messages.append({"role": "user", "content": wrong})
            continue
        # Every call gets its result, in order, before the model is asked again.
        refused = toolbox.refused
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
        if toolbox.only_asked and toolbox.refused == refused:
            # (A call refused beside the question has to be made again: an entry of the same message
            # would be lost.) A question is all the run did: it is the whole message. The model is not asked
            # for a reply to go with it.
            result.asked = True
            return result
    result.exhausted = True
    return result
