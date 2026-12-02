"""Test doubles: a scripted model and a chat that records what nheww sends."""

from __future__ import annotations

import itertools
import json

from nheww.llm import ToolCall, Turn
from nheww.models import Sender

ANA = Sender(telegram_id=111, name="Ana", username="ana_s")
BRUNO = Sender(telegram_id=222, name="Bruno", username=None)
CHAT = -1001

_call_ids = itertools.count(1)


def say(text: str) -> Turn:
    """A model turn that just answers."""
    return Turn(content=text, tool_calls=[], message={"role": "assistant", "content": text})


def use(*calls: tuple[str, dict]) -> Turn:
    """A model turn that calls tools: use(("record_transaction", {...}), ...)."""
    tool_calls = [
        ToolCall(id=f"call_{next(_call_ids)}", name=name, arguments=json.dumps(args))
        for name, args in calls
    ]
    message = {
        "role": "assistant",
        "content": None,
        "reasoning_content": "pensando...",
        "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
            for c in tool_calls
        ],
    }
    return Turn("", tool_calls, message, prompt_tokens=100, completion_tokens=20)


class FakeLLM:
    """Plays back scripted turns and records what the engine sent to the model."""

    def __init__(self) -> None:
        self.script: list[Turn | Exception] = []
        self.requests: list[list[dict]] = []
        self.tools: list[dict] = []
        self.images: list[bytes] = []
        self.audio: list[bytes] = []
        self.reading = "TYPE: Pix receipt\nTOTAL AMOUNT: R$ 89,90\nPAID TO: Padaria Pão Quente"
        self.transcript = "gastei trinta reais de uber hoje"

    def queue(self, *turns: Turn | Exception) -> None:
        self.script.extend(turns)

    async def chat(self, messages: list[dict], tools: list[dict]) -> Turn:
        self.requests.append([dict(m) for m in messages])
        self.tools = tools
        if not self.script:
            raise AssertionError("FakeLLM has no scripted turn left")
        turn = self.script.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn

    async def read_image(self, image: bytes, instructions: str) -> str:
        self.images.append(image)
        return self.reading

    async def transcribe(self, audio: bytes) -> str:
        self.audio.append(audio)
        return self.transcript

    @property
    def last_context(self) -> str:
        """The context block of the most recent run (its first user message)."""
        return self.requests[-1][1]["content"]

    def tool_results(self, request: int = -1) -> list[dict]:
        """The tool results the model had seen by the given request."""
        return [json.loads(m["content"]) for m in self.requests[request] if m["role"] == "tool"]


class FakeTransport:
    """Records everything nheww sends, and serves files by id."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.edits: list[tuple[int, str]] = []
        self.cleared: list[int] = []
        self.files: dict[str, bytes] = {}
        self._ids = itertools.count(5000)

    def _record(self, **message) -> int:
        message["id"] = next(self._ids)
        self.sent.append(message)
        return message["id"]

    async def send_text(self, chat_id, text, *, reply_to=None, buttons=None) -> int:
        return self._record(chat=chat_id, text=text, reply_to=reply_to, buttons=buttons)

    async def send_photo(self, chat_id, png, caption) -> int:
        return self._record(chat=chat_id, text=caption, photo=png)

    async def send_file(self, chat_id, kind, file_id, caption) -> int:
        return self._record(chat=chat_id, text=caption, file=file_id, kind=kind)

    async def edit_text(self, chat_id, message_id, text) -> None:
        self.edits.append((message_id, text))

    async def clear_buttons(self, chat_id, message_id) -> None:
        self.cleared.append(message_id)

    async def typing(self, chat_id) -> None:
        return None

    async def download(self, file_id) -> bytes:
        return self.files[file_id]

    @property
    def texts(self) -> list[str]:
        return [m["text"] for m in self.sent]
