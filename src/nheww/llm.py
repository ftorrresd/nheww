"""The model provider: chat with tools, receipt reading (vision) and speech-to-text.

DeepSeek speaks the OpenAI wire format, so the OpenAI SDK is used with DeepSeek's base URL.
Everything provider-specific lives in this file; the rest of the program sees the `LLM` protocol.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

import httpx
from openai import APIStatusError, AsyncOpenAI

from .config import Settings

log = logging.getLogger(__name__)

PAYMENT_REQUIRED = 402  # what DeepSeek answers when the balance is used up
NOT_THIS_AUDIO = (400, 413, 415, 422)  # another try with the same one ends the same way
TOP_UP = "https://platform.deepseek.com/top_up"  # where its error page sends whoever has none left
ANSWER_TOKENS = 16000
# For the reasoning about an extrato, which counts in them: 10 movimentos took up to 61,000 tokens with the highest level, and 20,000 with the ordinary one.
PATIENT_TOKENS, PATIENT_SECONDS = 64000, 600
PAGE_TOKENS = 8000  # a page of a statement in small print has some 100 lines, of 30 to 40 each
BALANCE_SECONDS = 20  # the longest that reading the balance may take


class OutOfCredits(Exception):
    """The provider refused a call because the account has no balance left.

    Retrying changes nothing until someone adds credits, so the engine holds its queue
    instead of treating this as an ordinary failure.
    """


class Unacceptable(Exception):
    """The provider does not take this audio, however often it is sent."""


class NotWhole(Exception):
    """The answer reached its longest and broke off, where all of it was needed."""


class UnexpectedAnswer(Exception):
    """The provider answered something other than what it documents. It never says what."""


@dataclass(frozen=True)
class Balance:
    """What is left in the account with the provider."""

    available: bool  # does the provider say that it is enough for calls to the model?
    left: Mapping[str, Decimal]  # by currency ("USD"); an account can have more than one
    add_at: str  # the page where a person adds credits


class Account(Protocol):
    async def balance(self) -> Balance:
        """Raises whatever went wrong. Its text may tell of the account: it is for no log."""
        ...


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text, validated by the tool that receives it


@dataclass
class Turn:
    content: str
    tool_calls: list[ToolCall]
    message: dict[str, Any]  # the assistant message exactly as it must be sent back
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0  # of the prompt, what the provider had already read (much cheaper)


def _cached(usage: Any) -> int:
    """DeepSeek tells it in a field of its own, which the SDK keeps although it does not know it."""
    return int(getattr(usage, "prompt_cache_hit_tokens", None) or 0)


class LLM(Protocol):
    """Every method raises OutOfCredits when the account has no balance left."""

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        hard: bool = False,
        patient: bool = False,
    ) -> Turn:
        """`patient`: the answer may be long and take long, which only a conferência has the time for. `hard`: so, and with the highest level of reasoning."""
        ...

    async def classify(self, instructions: str, content: str) -> Turn:
        """A short, cheap answer in JSON (no tools, no reasoning). Used by the first step."""
        ...

    async def read_image(
        self, pieces: Sequence[bytes], instructions: str, *, whole: bool = False
    ) -> str:
        """`pieces`: one picture, whole or cut from top to bottom. `whole`: it may be a page full of
        lines, and a reading without the last ones is none. Raises NotWhole then."""
        ...

    async def transcribe(self, audio: bytes) -> str:
        """The words said in an audio (audio.py), "" when there are none. Raises Unacceptable."""
        ...


async def _paid[T](call: Callable[[], Awaitable[T]]) -> T:
    """Run a provider call, turning "payment required" into OutOfCredits."""
    try:
        return await call()
    except APIStatusError as exc:
        if exc.status_code == PAYMENT_REQUIRED:
            raise OutOfCredits(str(exc)) from exc
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == PAYMENT_REQUIRED:
            raise OutOfCredits(str(exc)) from exc
        raise


def _balance(answer: Any) -> Balance:
    """From what GET /user/balance answers (https://api-docs.deepseek.com/api/get-user-balance).

    `total_balance` is the granted and the topped-up credits together, and both pay for calls.
    Amounts are text there, and never become a float here."""
    try:
        available = answer["is_available"]
        left = {one["currency"]: one["total_balance"] for one in answer["balance_infos"]}
    except (KeyError, TypeError) as exc:
        raise UnexpectedAnswer("a balance without its fields") from exc
    if not isinstance(available, bool) or not left:
        raise UnexpectedAnswer("a balance without its values")
    for currency, amount in left.items():
        if not (isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency)):
            raise UnexpectedAnswer("a balance in no currency")
        if not (isinstance(amount, str) and re.fullmatch(r"-?[0-9]{1,15}(\.[0-9]{1,9})?", amount)):
            raise UnexpectedAnswer("a balance that is no amount")
    return Balance(available, {name: Decimal(amount) for name, amount in left.items()}, TOP_UP)


def _image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"GIF8"):
        return "image/gif"
    return "image/jpeg"


class DeepSeek:
    def __init__(
        self,
        settings: Settings,
        *,
        chat_http: Any = None,  # httpx2.AsyncClient, injected by tests
        asr_http: httpx.AsyncClient | None = None,
    ) -> None:
        self._s = settings
        self._client = AsyncOpenAI(
            api_key=settings.deepseek_api_key,
            base_url=settings.llm_base_url,
            timeout=120,
            max_retries=2,
            http_client=chat_http,
        )
        self._asr_http = asr_http or httpx.AsyncClient(timeout=60)
        self._stt: AsyncOpenAI | None = None
        if settings.stt_provider == "openai":
            self._stt = AsyncOpenAI(
                api_key=settings.stt_api_key,
                base_url=settings.stt_base_url,
                timeout=60,
                max_retries=2,
            )

    async def close(self) -> None:
        await self._client.close()
        await self._asr_http.aclose()
        if self._stt is not None:
            await self._stt.close()

    def _thinking(self) -> dict[str, Any]:
        if self._s.reasoning_effort == "off":
            return {"thinking": {"type": "disabled"}}
        return {"thinking": {"type": "enabled"}, "reasoning_effort": self._s.reasoning_effort}

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        hard: bool = False,
        patient: bool = False,
    ) -> Turn:
        kwargs: dict[str, Any] = {
            "model": self._s.agent_model,
            "messages": messages,
            "max_tokens": ANSWER_TOKENS,
            "extra_body": self._thinking(),
        }
        client = self._client
        if hard:
            kwargs["extra_body"] = {"thinking": {"type": "enabled"}, "reasoning_effort": "max"}
        if hard or patient:
            kwargs["max_tokens"] = PATIENT_TOKENS
            # Whoever asks tries again by itself, later (engine.py): each try may be paid for.
            client = client.with_options(timeout=PATIENT_SECONDS, max_retries=0)
        if tools:
            kwargs["tools"] = tools
        response = await _paid(lambda: client.chat.completions.create(**kwargs))
        choice = response.choices[0]
        msg = choice.message
        if choice.finish_reason == "length":
            log.warning("model output was cut at max_tokens")

        calls = [
            ToolCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
            for c in (msg.tool_calls or [])
            if getattr(c, "function", None) is not None
        ]
        # In thinking mode DeepSeek requires reasoning_content to be sent back with the
        # assistant message for the rest of the tool loop; dropping it is a 400.
        message: dict[str, Any] = {"role": "assistant", "content": msg.content}
        reasoning = getattr(msg, "reasoning_content", None)
        if reasoning:
            message["reasoning_content"] = reasoning
        if calls:
            message["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.arguments},
                }
                for c in calls
            ]
        usage = response.usage
        return Turn(
            content=msg.content or "",
            tool_calls=calls,
            message=message,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            cached_tokens=_cached(usage),
        )

    async def classify(self, instructions: str, content: str) -> Turn:
        """One small JSON answer: no tools, no reasoning. `instructions` must mention JSON."""
        response = await _paid(
            lambda: self._client.chat.completions.create(
                model=self._s.router_model,
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": content},
                ],
                max_tokens=200,
                timeout=15,  # somebody's message waits for it; when it takes longer, a run decides
                response_format={"type": "json_object"},
                extra_body={"thinking": {"type": "disabled"}},
            )
        )
        text = response.choices[0].message.content or ""
        usage = response.usage
        return Turn(
            content=text.strip(),
            tool_calls=[],
            message={"role": "assistant", "content": text},
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            cached_tokens=_cached(usage),
        )

    async def read_image(
        self, pieces: Sequence[bytes], instructions: str, *, whole: bool = False
    ) -> str:
        """Read a receipt photo with the vision model and return its faithful description."""
        images = [
            f"data:{_image_mime(piece)};base64,{base64.b64encode(piece).decode('ascii')}"
            for piece in pieces
        ]
        response = await _paid(
            lambda: self._client.chat.completions.create(
                model=self._s.vision_model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": instructions},
                            *({"type": "image_url", "image_url": {"url": url}} for url in images),
                        ],
                    }
                ],
                max_tokens=PAGE_TOKENS if whole else 2000,
                extra_body={"thinking": {"type": "disabled"}},  # pure perception, no reasoning
            )
        )
        if whole and response.choices[0].finish_reason == "length":
            raise NotWhole
        return (response.choices[0].message.content or "").strip()

    async def transcribe(self, audio: bytes) -> str:
        try:
            return await self._transcribe(audio)
        except (APIStatusError, httpx.HTTPStatusError) as exc:
            if exc.response.status_code in NOT_THIS_AUDIO:
                raise Unacceptable(str(exc)) from exc
            raise

    async def _transcribe(self, audio: bytes) -> str:
        if (stt := self._stt) is not None:
            result = await _paid(
                lambda: stt.audio.transcriptions.create(
                    file=("audio.wav", audio, "audio/wav"), model=self._s.stt_model, language="pt"
                )
            )
            return result.text.strip()

        async def deepseek_asr() -> httpx.Response:
            response = await self._asr_http.post(
                f"{self._s.llm_base_url.rstrip('/')}/v1/tools/asr",
                headers={"Authorization": f"Bearer {self._s.deepseek_api_key}"},
                files={"file": ("audio.wav", audio, "audio/wav")},
            )
            response.raise_for_status()
            return response

        return str((await _paid(deepseek_asr)).json()["text"]).strip()

    async def balance(self) -> Balance:
        async with asyncio.timeout(BALANCE_SECONDS):
            response = await self._asr_http.get(
                f"{self._s.llm_base_url.rstrip('/')}/user/balance",
                headers={"Authorization": f"Bearer {self._s.deepseek_api_key}"},
            )
        response.raise_for_status()
        try:
            answer = response.json()
        except ValueError as exc:
            raise UnexpectedAnswer("a balance that is no JSON") from exc
        return _balance(answer)
