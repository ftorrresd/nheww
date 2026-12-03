"""Test doubles: a scripted model and a chat that records what nheww sends."""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

from nheww.llm import ToolCall, Turn
from nheww.models import Sender, User
from nheww.store import Store

KEY = "chave-de-teste"  # the access key of the test household
# In a private chat the chat's id is the person's id: Ana's chat is 111, Bruno's is 222.
ANA = Sender(telegram_id=111, name="Ana Telegram", username="ana_s")
BRUNO = Sender(telegram_id=222, name="Bruno Telegram", username=None)
CARLA = Sender(telegram_id=333, name="Carla Telegram", username=None)

_call_ids = itertools.count(1)


def ago(**delta: float) -> datetime:
    """A moment in the past, to put in a TIMESTAMP column: ago(seconds=1), ago(hours=2)."""
    return datetime.now(UTC) - timedelta(**delta)


def wall_clock(text: str, tz: tzinfo) -> datetime:
    """An entry's occurred_at or input_at, household time as stored, as an aware datetime."""
    return datetime.fromisoformat(text).replace(tzinfo=tz)


async def let_in(store: Store, sender: Sender, name: str) -> User:
    """A person who already gave the key and their name (the gate's own tests do it for real)."""
    user = await store.meet_user(sender, sender.telegram_id)
    await store.accept_key(user.id)
    active = await store.activate_user(user.id, name)
    assert active is not None
    return active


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


def talking_to(messages: list[dict]) -> str:
    """Whose run this is: the name in the context block ("nobody..." for a scheduled task)."""
    found = re.search(r"^You are talking to: (.+)$", messages[1]["content"], re.MULTILINE)
    return found.group(1) if found else ""


def said(messages: list[dict]) -> str:
    """The message being answered, as the context shows it: "[Ana] paguei 45 no almoço"."""
    lines = messages[1]["content"].split("# This conversation")[1].splitlines()
    marker = next(i for i, line in enumerate(lines) if "NEW MESSAGE" in line)
    return next(line for line in reversed(lines[:marker]) if line.startswith("["))


class FakeLLM:
    """Plays back scripted turns and records what the engine sent to the model.

    People are served at the same time, so with more than one person talking the order in
    which their runs reach the model is not fixed. `queue_for` scripts one person's runs;
    `respond` replaces the script with a function, for tests that need the model to be slow
    or to react to what it was sent.
    """

    def __init__(self) -> None:
        self.script: list[Turn | Exception] = []
        self.scripts: dict[str, list[Turn | Exception]] = {}
        self.respond: Callable[[list[dict]], Awaitable[Turn]] | None = None
        self.requests: list[list[dict]] = []
        self.tools: list[dict] = []
        # The router: scripted answers, and what it was asked each time.
        self.routes: list[str | Exception] = []
        self.routed: list[str] = []
        self.images: list[bytes] = []
        self.audio: list[bytes] = []
        self.reading = "TYPE: Pix receipt\nTOTAL AMOUNT: R$ 89,90\nPAID TO: Padaria Pão Quente"
        self.transcript = "gastei trinta reais de uber hoje"
        self.perception_error: Exception | None = None

    def queue(self, *turns: Turn | Exception) -> None:
        self.script.extend(turns)

    def queue_for(self, name: str, *turns: Turn | Exception) -> None:
        """Script the runs of one person, whatever the others are doing meanwhile."""
        self.scripts.setdefault(name, []).extend(turns)

    def route(self, *answers: str | Exception) -> None:
        self.routes.extend(answers)

    async def chat(self, messages: list[dict], tools: list[dict]) -> Turn:
        self.requests.append([dict(m) for m in messages])
        self.tools = tools
        if self.respond is not None:
            return await self.respond(messages)
        script = self.scripts.get(talking_to(messages)) or self.script
        if not script:
            raise AssertionError("FakeLLM has no scripted turn left")
        turn = script.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn

    async def classify(self, instructions: str, content: str) -> Turn:
        self.routed.append(content)
        if not self.routes:
            raise AssertionError("FakeLLM has no scripted route left")
        answer = self.routes.pop(0)
        if isinstance(answer, Exception):
            raise answer
        message = {"role": "assistant", "content": answer}
        return Turn(answer, [], message, prompt_tokens=50, completion_tokens=5)

    async def read_image(self, image: bytes, instructions: str) -> str:
        if self.perception_error is not None:
            raise self.perception_error
        self.images.append(image)
        return self.reading

    async def transcribe(self, audio: bytes) -> str:
        if self.perception_error is not None:
            raise self.perception_error
        self.audio.append(audio)
        return self.transcript

    @property
    def last_context(self) -> str:
        """The context block of the most recent run (its first user message)."""
        return self.requests[-1][1]["content"]

    def tool_results(self, request: int = -1) -> list[dict]:
        """The tool results the model had seen by the given request."""
        return [json.loads(m["content"]) for m in self.requests[request] if m["role"] == "tool"]


# What nheww says about a subject itself: a last line, in italics (plain when Telegram refused
# the formatting), when it now waits for the person ("Assunto 3: aguardo sua resposta até
# 21:40.") or when a subject it had waited on is resolved ("Assunto 3 resolvido."). That a
# subject was forgotten is a message of its own.
_LINE = re.compile(
    r"\n\n(?:<i>)?(Assunto \d+(?:: aguardo sua resposta até \d{1,2}:\d{2}| resolvido)\.)(?:</i>)?\Z"
)
THREAD_NOTICE = re.compile(r"^⚠️ Assunto \d+: ")
WAITING = re.compile(r"\AAssunto (\d+): aguardo sua resposta até \d{1,2}:\d{2}\.\Z")


def unframe(text: str) -> tuple[str, str | None]:
    """A message as it was sent -> (what was said, the line about its subject or None)."""
    line = _LINE.search(text)
    return (text[: line.start()], line.group(1)) if line else (text, None)


# The card of an entry: six lines the engine puts into a message, whatever the model wrote
# (text.entry_card). Like the line about the subject, it is taken out of what most tests read.
_CARD = re.compile(r"(?:• [^\n]*\n){5}• Lançamento: [^\n]*")
TEST_TZ = ZoneInfo("America/Sao_Paulo")  # the household's clock in the tests (conftest.py)


def uncard(text: str) -> tuple[str, list[str]]:
    """A message -> (what was said around the cards, the cards in it)."""
    cards = _CARD.findall(text)
    if not cards:
        return text, []
    said = "\n\n".join(part.strip("\n") for part in _CARD.split(text) if part.strip("\n"))
    return said, cards


def card(party: str, amount: str, category: str, method: str, number: int | None = None, *, label: str = "Pago a", date: str | None = None) -> str:
    """The card of an entry as the engine writes it. `method` and `party` as shown; "" for one
    that is still to be given (or, for the method of a recorded entry, not given). `date` as
    shown ("01/12/2026"); left out, it is today's: the day of a message sent now."""
    missing = "<i>a informar</i>"
    paid = f"<b>{method}</b>" if method else ("<i>não informada</i>" if number else missing)
    day = date or f"{datetime.now(TEST_TZ):%d/%m/%Y}"
    return "\n".join([
        f"• {label}: " + (f"<b>{party}</b>" if party else missing),
        "• Valor: " + (f"<b>{amount}</b>" if amount else missing),
        f"• Data: <b>{day}</b>",
        "• Categoria: " + (f"<b>{category}</b>" if category else missing),
        f"• Forma de pagamento: {paid}",
        "• Lançamento: " + (f"<b>#{number}</b>" if number else "<i>ainda não registrado</i>"),
    ])


def waiting(thread_id: int) -> re.Pattern:
    """The line that says nheww waits on this subject, whatever the time it gives."""
    return re.compile(rf"\AAssunto {thread_id}: aguardo sua resposta até \d{{1,2}}:\d{{2}}\.\Z")


class FakeTransport:
    """Records everything nheww sends, and serves files by id.

    The last message nheww sends at a time may end with a line about its subject (it waits for
    the person, or a subject it had waited on is resolved). Most tests are about what is said,
    so that line is taken out of the message and kept apart, as a notice:

    - `raw` is the messages exactly as they were sent;
    - `sent` is the messages without the line about their subject and without the cards of
      the entries they are about;
    - `cards` is those cards, each with the message it came in ("in");
    - `notices` is those lines, each with the message it came in ("in"), and the message that
      tells a person that a subject was forgotten;
    - `everything` is what a person reads from top to bottom: what was said, then the line.
    """

    def __init__(self) -> None:
        self.raw: list[dict] = []
        self.everything: list[dict] = []
        self.sent: list[dict] = []
        self.cards: list[dict] = []
        self.notices: list[dict] = []
        self.edits: list[tuple[int, str]] = []
        self.cleared: list[int] = []
        self.deleted: list[tuple[int, int]] = []  # (chat, message id)
        # Each "typing…" signal: the chat, and how many messages had gone out by then.
        self.typed: list[tuple[int, int]] = []
        self.files: dict[str, bytes] = {}
        self._ids = itertools.count(5000)

    def _record(self, **message) -> int:
        message["id"] = next(self._ids)
        self.raw.append(dict(message))
        message["text"], line = unframe(message["text"] or "")
        message["text"], cards = uncard(message["text"])
        self.cards += [{"chat": message["chat"], "text": text, "id": message["id"], "in": message} for text in cards]
        alone = THREAD_NOTICE.match(message["text"]) and "photo" not in message
        (self.notices if alone else self.sent).append(message)
        self.everything.append(message)
        if line:
            entry = {"chat": message["chat"], "text": line, "reply_to": message.get("reply_to"), "id": message["id"], "in": message}
            self.notices.append(entry)
            self.everything.append(entry)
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

    async def delete_message(self, chat_id, message_id) -> None:
        self.deleted.append((chat_id, message_id))

    async def typing(self, chat_id) -> None:
        self.typed.append((chat_id, len(self.raw)))

    async def download(self, file_id) -> bytes:
        return self.files[file_id]

    @property
    def texts(self) -> list[str]:
        return [m["text"] for m in self.sent]

    def to(self, chat_id: int) -> list[str]:
        """The texts sent to one person's chat, without the lines about subjects."""
        return [m["text"] for m in self.sent if m["chat"] == chat_id]

    def all_to(self, chat_id: int) -> list[str]:
        """What one person reads, top to bottom: the lines about subjects included, each as
        an item of its own."""
        return [m["text"] for m in self.everything if m["chat"] == chat_id]

    def raw_to(self, chat_id: int) -> list[str]:
        """The messages one person received, exactly as they were sent."""
        return [m["text"] for m in self.raw if m["chat"] == chat_id]
