"""The engine: one inbound event in; ledger changes and chat messages out.

The engine knows nothing about Telegram. It talks to a `Transport` (Telegram in production, a
terminal for local testing, a fake in tests) and keeps all conversation state in the database:
every run rebuilds its context from the thread it belongs to.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from typing import Protocol

from .agent import run_agent
from .config import Settings
from .llm import LLM
from .models import Inbound, Member, OutChart, OutFile, OutQuestion
from .perception import PerceptionError, perceive
from .prompts import SYSTEM_PROMPT, build_context
from .store import Store
from .text import apply_mentions, mention_html, split_message, to_telegram_html
from .tools import RunState, Toolbox

log = logging.getLogger(__name__)

# Fixed messages follow the tone the prompt asks of the model: serious and direct, and no emoji
# other than the three status marks: ✅ done, ⚠️ needs attention, ❌ failed.
MSG_ERROR = (
    "❌ Ocorreu um erro e a solicitação não foi concluída. "
    "Envie a mensagem novamente em alguns instantes."
)
MSG_LIMIT = "⚠️ O limite diário de mensagens foi atingido. O atendimento será retomado amanhã."
MSG_EMPTY = "❌ Não foi possível concluir a solicitação. Reformule a mensagem e envie novamente."

Buttons = list[tuple[str, str]]  # (label, callback data)


class Transport(Protocol):
    """How the engine reaches the chat. Message ids are the chat's own (Telegram's)."""

    async def send_text(
        self,
        chat_id: int,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: Buttons | None = None,
    ) -> int: ...

    async def send_photo(self, chat_id: int, png: bytes, caption: str) -> int: ...

    async def send_file(self, chat_id: int, kind: str, file_id: str, caption: str) -> int: ...

    async def edit_text(self, chat_id: int, message_id: int, text: str) -> None: ...

    async def clear_buttons(self, chat_id: int, message_id: int) -> None: ...

    async def typing(self, chat_id: int) -> None: ...

    async def download(self, file_id: str) -> bytes: ...


def _with_changes(message: str, changes: Sequence[str]) -> str:
    if not changes:
        return message
    done = "\n".join(f"• {html.escape(change)}" for change in changes)
    return f"{message}\n\nAções concluídas antes da falha:\n{done}"


_ENTRY_NUMBER = re.compile(r"#(\d+)\b")


def _with_unreported(reply: str, changes: Sequence[str]) -> str:
    """Nothing is written to the ledger without the group being told.

    The model is asked to confirm every entry it records, changes or deletes, and now and then
    it does not (seen when a question of its own was still open). A saved change whose entry
    number the reply never mentions is added to the reply from the record of what was done.
    """
    mentioned = set(_ENTRY_NUMBER.findall(reply))
    missing = [
        f"✅ {change}"
        for change in changes
        if (number := _ENTRY_NUMBER.search(change)) and number.group(1) not in mentioned
    ]
    return "\n\n".join(part for part in (reply.strip(), "\n".join(missing)) if part)


class Engine:
    def __init__(self, settings: Settings, store: Store, llm: LLM, transport: Transport) -> None:
        self.settings = settings
        self.store = store
        self.llm = llm
        self.transport = transport
        self.lock = asyncio.Lock()  # one run at a time: a household never needs more
        self.on_question: Callable[[], None] = lambda: None  # set by the scheduler

    # --- entry points ----------------------------------------------------------------------------

    async def handle(self, ev: Inbound) -> None:
        """Process a message or button tap from an authorized member. Never raises."""
        async with self.lock:
            try:
                member = await self.store.upsert_member(ev.sender)
                if ev.button is not None:
                    await self._handle_button(ev, member)
                else:
                    await self._handle_message(ev, member)
            except PerceptionError as exc:
                await self._say(ev.chat_id, str(exc), ev.message_id)
            except Exception:
                log.exception("could not handle inbound event")
                await self._say(ev.chat_id, MSG_ERROR, ev.message_id)

    async def run_task(self, chat_id: int, instruction: str) -> None:
        """Run the agent on a scheduled instruction (weekly or monthly summary). Never raises."""
        async with self.lock:
            try:
                thread_id = await self.store.create_thread(chat_id)
                await self.store.add_message(
                    thread_id=thread_id,
                    chat_id=chat_id,
                    direction="in",
                    kind="system",
                    text=instruction,
                )
                await self._run(thread_id, chat_id, None, reply_to=None)
            except Exception:
                log.exception("scheduled task failed")

    async def remind(self, question: dict) -> None:
        """Nudge whoever owes an answer, replying to the original question."""
        async with self.lock:
            members = await self.store.list_members()
            member = next((m for m in members if m.id == question["to_member_id"]), None)
            who = f"{mention_html(member)}, esta" if member else "Esta"
            text = f"⚠️ {who} pergunta ainda aguarda resposta."
            await self.store.mark_reminded(question["id"])
            message_id = await self.transport.send_text(
                question["chat_id"], text, reply_to=question["tg_message_id"]
            )
            await self.store.add_message(
                thread_id=question["thread_id"],
                chat_id=question["chat_id"],
                direction="out",
                kind="text",
                tg_message_id=message_id,
                text=text,
            )

    async def expire(self, question: dict) -> None:
        """Give up on a question nobody answered; its buttons go away."""
        async with self.lock:
            await self.store.expire_question(question["id"])
            if question["options"] and question["tg_message_id"]:
                await self._quiet(
                    self.transport.clear_buttons(question["chat_id"], question["tg_message_id"])
                )

    # --- inbound ---------------------------------------------------------------------------------

    async def _handle_message(self, ev: Inbound, member: Member) -> None:
        if ev.message_id is not None and await self.store.message_exists(ev.chat_id, ev.message_id):
            log.info("ignoring redelivered message %s", ev.message_id)
            return
        # Which conversation is this? A reply belongs to the conversation of the message it
        # answers. Anything else continues the previous conversation while that one is fresh
        # ("pix", typed right after nheww's question), and otherwise starts a new one.
        thread_id = None
        attachments, unsupported = list(ev.attachments), list(ev.unsupported)
        if ev.reply_to_message_id is not None:
            thread_id = await self.store.thread_of(ev.chat_id, ev.reply_to_message_id)
            if thread_id is None:
                # A reply to a message nheww never read: that message comes along as the subject.
                attachments += ev.quoted_attachments
                unsupported += ev.quoted_unsupported
        elif self.settings.follow_up_minutes:
            fresh = datetime.now(self.settings.tz) - timedelta(
                minutes=self.settings.follow_up_minutes
            )
            thread_id = await self.store.recent_thread(ev.chat_id, fresh)
        continuing = thread_id is not None

        # Read the attachments before anything is stored: if one cannot be read, the person is
        # told why and can simply send it again.
        await self._typing(ev.chat_id)
        members = await self.store.list_members()
        readings: list[str] = []
        seen_before: list[list[int] | None] = []
        for attachment in attachments:
            data = await self.transport.download(attachment.file_id)
            readings.append(await perceive(self.llm, data, attachment, members))
            seen_before.append(await self.store.transactions_for_file(attachment.file_unique_id))

        if thread_id is None:
            thread_id = await self.store.create_thread(ev.chat_id)
        text = ev.text.strip()
        if unsupported:  # a note for the model, so it can tell the person
            text = (
                f"{text}\n[also sent, but nheww cannot read it: {', '.join(unsupported)}]".strip()
            )
        message_id = await self.store.add_message(
            thread_id=thread_id,
            chat_id=ev.chat_id,
            direction="in",
            kind="media" if attachments else "text",
            tg_message_id=ev.message_id,
            member_id=member.id,
            text=text or None,
            quoted=ev.quoted,
        )
        hints: list[str] = []
        for attachment, reading, previous in zip(attachments, readings, seen_before, strict=True):
            attachment_id = await self.store.add_attachment(
                message_id, attachment.kind, attachment.file_id, attachment.file_unique_id, reading
            )
            if previous is not None:
                made = (
                    "Entries already made from it: " + ", ".join(f"#{i}" for i in previous)
                    if previous
                    else "No valid entry has come from it so far"
                )
                hints.append(
                    f"Attachment #{attachment_id} is a file that was already sent before. {made}."
                )

        if continuing:
            await self._close_questions(thread_id, member, text or " ".join(readings))
        await self._run(
            thread_id, ev.chat_id, member, reply_to=ev.message_id, hints=hints, at=ev.sent_at
        )

    async def _handle_button(self, ev: Inbound, member: Member) -> None:
        question_id, index = ev.button or (0, 0)
        question = await self.store.get_question(question_id)
        if (
            question is None
            or question["status"] != "open"
            or not 0 <= index < len(question["options"])
        ):
            return  # stale button: someone already answered, or the question expired
        option = question["options"][index]
        if not await self.store.answer_question(question_id, option, member.id):
            return
        if question["tg_message_id"]:
            answered = (
                f"{to_telegram_html(question['text'])}\n\n"
                f"✅ <b>{html.escape(option)}</b> — {html.escape(member.name)}"
            )
            await self._quiet(
                self.transport.edit_text(question["chat_id"], question["tg_message_id"], answered)
            )
        await self.store.add_message(
            thread_id=question["thread_id"],
            chat_id=ev.chat_id,
            direction="in",
            kind="button",
            member_id=member.id,
            text=option,
        )
        await self._run(question["thread_id"], ev.chat_id, member, reply_to=None)

    async def _close_questions(self, thread_id: int, member: Member, answer: str) -> None:
        """A new message in a thread answers (or supersedes) the question that was open in it."""
        for question in await self.store.open_questions(thread_id):
            closed = await self.store.answer_question(question["id"], answer, member.id)
            if closed and question["options"] and question["tg_message_id"]:
                await self._quiet(
                    self.transport.clear_buttons(question["chat_id"], question["tg_message_id"])
                )

    # --- the run ---------------------------------------------------------------------------------

    async def _run(
        self,
        thread_id: int,
        chat_id: int,
        member: Member | None,
        *,
        reply_to: int | None,
        hints: Sequence[str] = (),
        at: datetime | None = None,
    ) -> None:
        now = datetime.now(self.settings.tz)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if await self.store.runs_since(midnight) >= self.settings.daily_run_limit:
            await self._say(chat_id, MSG_LIMIT, reply_to, thread_id)
            return

        # The moment of the input: when the message was sent (now, for a button tap or a
        # scheduled task). It is what "hoje" and "ontem" are counted from, and the input
        # timestamp of whatever this run records, even if the bot only got to it later.
        moment = at.astimezone(self.settings.tz) if at is not None else now
        members = await self.store.list_members()
        run = RunState(thread_id=thread_id, chat_id=chat_id, member=member, input_at=moment)
        toolbox = Toolbox(self.store, self.settings, run, members)
        context = build_context(
            now=moment,
            currency=self.settings.currency,
            members=members,
            categories=await self.store.list_categories(),
            notes=await self.store.list_notes(),
            transcript=await self.store.thread_transcript(thread_id),
            transactions=await self.store.thread_transactions(thread_id),
            hints=hints,
        )
        try:
            result = await run_agent(
                self.llm,
                SYSTEM_PROMPT,
                context,
                toolbox,
                max_steps=self.settings.max_steps,
                on_step=lambda: self._typing(chat_id),
            )
        except Exception as exc:
            log.exception("agent run failed")
            await self.store.add_run(
                thread_id,
                steps=0,
                tool_calls=toolbox.calls,
                prompt_tokens=0,
                completion_tokens=0,
                error=repr(exc)[:500],
            )
            await self._say(chat_id, _with_changes(MSG_ERROR, run.changes), reply_to, thread_id)
            return

        await self.store.add_run(
            thread_id,
            steps=result.steps,
            tool_calls=toolbox.calls,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            error="step limit reached" if result.exhausted else None,
        )
        # One line per run, without anything the couple wrote: the logs stay free of their data.
        log.info(
            "run thread=%s steps=%s tools=%s tokens=%s+%s seconds=%.1f",
            thread_id,
            result.steps,
            toolbox.calls,
            result.prompt_tokens,
            result.completion_tokens,
            (datetime.now(self.settings.tz) - now).total_seconds(),
        )
        if result.exhausted:
            text = _with_changes(MSG_EMPTY, run.changes)
        else:
            text = _with_unreported(result.text, run.changes)
        await self._deliver(run, text, members, reply_to, model_text=not result.exhausted)

    async def _deliver(
        self,
        run: RunState,
        text: str,
        members: Sequence[Member],
        reply_to: int | None,
        *,
        model_text: bool,
    ) -> None:
        """Send the answer, then charts and files, then the question (so its buttons come last)."""
        sent = 0
        if text.strip():
            body = apply_mentions(to_telegram_html(text), members) if model_text else text
            for part in split_message(body):
                message_id = await self.transport.send_text(
                    run.chat_id, part, reply_to=reply_to if sent == 0 else None
                )
                await self._record_out(run, "text", message_id, text if sent == 0 else None)
                sent += 1

        questions = [item for item in run.outbox if isinstance(item, OutQuestion)]
        for item in run.outbox:
            if isinstance(item, OutChart):
                message_id = await self.transport.send_photo(
                    run.chat_id, item.png, html.escape(item.caption)
                )
                await self._record_out(run, "chart", message_id, item.caption)
            elif isinstance(item, OutFile):
                message_id = await self.transport.send_file(
                    run.chat_id, item.kind, item.file_id, html.escape(item.caption)
                )
                await self._record_out(run, "file", message_id, item.caption)
            else:
                continue
            sent += 1

        for item in questions:
            question_id = await self.store.add_question(
                run.thread_id,
                item.to_member.id if item.to_member else None,
                item.transaction_id,
                item.text,
                item.options,
            )
            prefix = f"{mention_html(item.to_member)} " if item.to_member else ""
            buttons = [(option, f"q:{question_id}:{i}") for i, option in enumerate(item.options)]
            message_id = await self.transport.send_text(
                run.chat_id,
                prefix + to_telegram_html(item.text),
                reply_to=reply_to if sent == 0 else None,
                buttons=buttons or None,
            )
            stored = await self._record_out(run, "question", message_id, item.text)
            await self.store.attach_question_message(question_id, stored)
            sent += 1
            self.on_question()

        if sent == 0:
            await self._say(run.chat_id, MSG_EMPTY, reply_to, run.thread_id)

    # --- small helpers ---------------------------------------------------------------------------

    async def _record_out(self, run: RunState, kind: str, message_id: int, text: str | None) -> int:
        return await self.store.add_message(
            thread_id=run.thread_id,
            chat_id=run.chat_id,
            direction="out",
            kind=kind,
            tg_message_id=message_id,
            text=text,
        )

    async def _say(
        self, chat_id: int, text: str, reply_to: int | None, thread_id: int | None = None
    ) -> None:
        """Send a fixed message; failures are logged, because this is already the fallback path."""
        try:
            message_id = await self.transport.send_text(chat_id, text, reply_to=reply_to)
            if thread_id is not None:
                await self.store.add_message(
                    thread_id=thread_id,
                    chat_id=chat_id,
                    direction="out",
                    kind="text",
                    tg_message_id=message_id,
                    text=text,
                )
        except Exception:
            log.exception("could not send message to chat %s", chat_id)

    async def _typing(self, chat_id: int) -> None:
        await self._quiet(self.transport.typing(chat_id))

    @staticmethod
    async def _quiet(action: Awaitable[None]) -> None:
        """Cosmetic chat updates (typing, removing buttons) must never fail a run."""
        try:
            await action
        except Exception as exc:
            log.debug("cosmetic chat update failed: %s", exc)
