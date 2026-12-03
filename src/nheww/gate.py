"""The gate: who is let in, and what may be destroyed.

These rules are enforced by the program, not asked of the model:

1. Login. Nobody is listened to until they have typed the access key and then given a name.
   Until both are done, nothing the person sends goes any further than this module.
2. Destructive operations. When the model asks to delete an entry, merge categories or delete
   a memory note, nothing happens. The person must type the access key and then "sim"; any
   other answer cancels. Only then does this module execute the operation.
3. The key itself. A message that is the key is consumed here and deleted from the chat. It is
   never queued, never stored, never sent to the model.

What the gate says is fixed text in Brazilian Portuguese.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .config import DAILY_HOUR, MONTHLY_HOUR, WEEKLY_HOUR, Settings
from .models import Change, Inbound, User
from .store import Store, StoreError
from .text import normalize
from .tools import execute_destructive

log = logging.getLogger(__name__)

MAX_WRONG_KEYS = 5  # wrong keys in a row before the person is ignored for a while
BLOCK_MINUTES = 60
NAME_LENGTH = (2, 40)
YES = ("sim", "yes")
# /start is what Telegram's own "Iniciar" button sends, and its name cannot be changed;
# /entrar is the same thing in Portuguese. Both are the way in: they ask for the key.
LOGIN_COMMANDS = ("/start", "/entrar")

# The gate speaks as nheww does everywhere else: an assistant, in the first person, serious and
# courteous. What it says is fixed text all the same; the model has no part in it.
MSG_LOGIN = (
    "Olá. Sou o nheww, o assistente financeiro desta casa. O acesso é restrito: para começar, "
    "informe a chave de acesso, por favor."
)
MSG_WRONG_KEY = "❌ Essa não é a chave de acesso. Tente novamente, por favor."
MSG_BLOCKED = f"❌ Chave incorreta mais uma vez. Por segurança, bloqueei o acesso por {BLOCK_MINUTES} minutos."
MSG_KEY_ACCEPTED = "✅ Chave aceita. Como devo chamar você?"
MSG_NAME_NEEDED = "⚠️ Preciso do seu nome em uma mensagem de texto, com 2 a 40 caracteres."
MSG_NAME_TAKEN = "⚠️ Já atendo alguém com esse nome. Informe outro, por favor."
MSG_STRAY_KEY = (
    "⚠️ Não há nenhuma operação aguardando a chave de acesso. Apaguei a mensagem por segurança."
)
MSG_AUTH_KEY = (
    "Para autorizar, informe a chave de acesso. Qualquer outra resposta cancela a operação."
)
MSG_AUTH_CONFIRM = (
    "✅ Chave aceita. Para confirmar, responda <b>sim</b>. "
    "Qualquer outra resposta cancela a operação."
)
MSG_AUTH_WRONG_KEY = "❌ Chave incorreta. Cancelei a operação e nada foi alterado."
MSG_AUTH_CANCELLED = "❌ Operação cancelada. Nada foi alterado."


def welcome(name: str) -> str:
    return f"✅ Prazer, {name}. O seu cadastro está concluído."


def already_in(name: str) -> str:
    return f"✅ Você já tem acesso, {name}."


def in_minutes(minutes: int) -> str:
    return "1 minuto" if minutes == 1 else f"{minutes} minutos"


def help_text(settings: Settings) -> str:
    lines = [
        "• Informe um gasto ou uma receita, por texto ou áudio.",
        "• Envie a foto ou o PDF de um comprovante.",
        "• Diga quem recebeu ou quem pagou (um estabelecimento, uma empresa ou uma pessoa): "
        "todo lançamento tem um. Se faltar, eu pergunto antes de registrar. Com o tempo, o "
        "histórico de cada um me mostra como classificar os próximos lançamentos.",
        "• Faça perguntas: <i>quanto gastamos com mercado este mês?</i>",
        "• Quando preciso de uma resposta sua, a mensagem termina com o número do assunto e o "
        "horário até quando aguardo: <i>Assunto 12: aguardo sua resposta até 21:40.</i> "
        f"Responda em até {in_minutes(settings.thread_minutes)}, por texto ou tocando em um dos "
        "botões. Quando o assunto termina, aviso que foi resolvido.",
        f"• Você pode continuar uma conversa: por {in_minutes(settings.thread_minutes)} depois de "
        "uma resposta minha, ainda a tenho em mente (<i>e em outubro?</i>, <i>foi 54, não "
        "45</i>). Depois disso, use <b>Responder</b> na mensagem que quer continuar, mesmo "
        "antiga: a conversa dela vem junto.",
        "• Ao usar <b>Responder</b> em uma mensagem de um assunto em aberto, a mensagem "
        "continua esse assunto.",
        "• Para corrigir um lançamento, informe a correção e o número dele (por exemplo, #12).",
        "• Excluir um lançamento exige a chave de acesso e uma confirmação.",
        "• Aviso os demais usuários de cada lançamento e de cada alteração.",
    ]
    reports = [
        text
        for wanted, text in (
            (settings.daily_summary, f"diário, todos os dias às {DAILY_HOUR}h"),
            (settings.weekly_summary, f"semanal, às segundas-feiras às {WEEKLY_HOUR}h"),
            (settings.monthly_summary, f"mensal, no dia 1º às {MONTHLY_HOUR}h"),
        )
        if wanted
    ]
    if reports:
        lines.append(f"• Relatórios (horário de {settings.place}): {'; '.join(reports)}.")
    return (
        "Sou o <b>nheww</b>. Registro os gastos e as receitas da casa e respondo a perguntas "
        "sobre eles.\n\n" + "\n".join(lines)
    )


class GateTransport(Protocol):
    async def send_text(self, chat_id: int, text: str, *, reply_to: int | None = None) -> int: ...

    async def delete_message(self, chat_id: int, message_id: int) -> None: ...


# Tells the other users what `user` did, in pt-BR: a line per change, and the card of each
# entry that was changed.
Announce = Callable[[User, Sequence[Change]], Awaitable[None]]


class Tell(Protocol):
    """Says something in a person's thread (thread id, chat id, text). The engine does it, so
    that the message carries what it has to say about the subject itself: with `until`, that
    nheww waits for the person until then; with `last`, that the subject is resolved, if
    nothing else keeps it open."""

    async def __call__(
        self,
        thread_id: int,
        chat_id: int,
        text: str,
        *,
        last: bool = False,
        until: datetime | None = None,
    ) -> None: ...


class Gate:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        transport: GateTransport,
        announce: Announce,
        tell: Tell,
    ) -> None:
        self.settings = settings
        self.store = store
        self.transport = transport
        self.announce = announce
        self.tell = tell
        self.lock = asyncio.Lock()  # one decision at a time: two messages cannot race a login

    def is_key(self, text: str) -> bool:
        """Is this message the access key and nothing else? Upper and lower case are the same
        (a phone capitalises the first letter of a message). Compared in constant time."""
        key = self.settings.access_key.strip().casefold()
        return bool(key) and hmac.compare_digest(text.strip().casefold().encode(), key.encode())

    async def admit(self, ev: Inbound) -> User | None:
        """Return the user when the event should be worked on; None when the gate dealt with
        it (login step, authorization step, help) or it must be ignored."""
        async with self.lock:
            return await self._admit(ev, datetime.now(UTC))

    # --- login -----------------------------------------------------------------------------------

    async def _admit(self, ev: Inbound, now: datetime) -> User | None:
        if ev.chat_id != ev.sender.telegram_id:
            return None  # not a private chat (there, the chat id is the person's id): ignored
        user = await self.store.get_user(ev.sender.telegram_id)
        first_contact = user is None
        if user is None:
            user = await self.store.meet_user(ev.sender, ev.chat_id)
        if user.blocked_until is not None:
            if now < user.blocked_until:
                return None  # silence: every answer would be one more guess granted
            await self.store.unblock(user.id)
            user = replace(user, failed_keys=0, blocked_until=None)

        if ev.button is not None:
            return user if user.active else None
        key = self.is_key(ev.text)
        if key and ev.message_id is not None:
            await self._quiet(self.transport.delete_message(ev.chat_id, ev.message_id))

        if user.status == "awaiting_key":
            await self._key_step(ev, user, key, first_contact, now)
            return None
        if user.status == "awaiting_name":
            await self._name_step(ev, user, key)
            return None

        pending = await self.store.pending_authorization(user.id, now)
        if pending is not None:
            await self._authorization_step(ev, user, pending, key)
            return None
        if key:
            await self._say(ev.chat_id, MSG_STRAY_KEY)
            return None
        if ev.text.startswith("/"):
            text = help_text(self.settings)
            if ev.text.split()[0].split("@")[0].lower() in LOGIN_COMMANDS:
                text = f"{already_in(user.name or '')}\n\n{text}"
            await self._say(ev.chat_id, text)
            return None
        if not (ev.text or ev.attachments or ev.unsupported):
            return None
        return user

    async def _key_step(
        self, ev: Inbound, user: User, key: bool, first_contact: bool, now: datetime
    ) -> None:
        if key:
            await self.store.accept_key(user.id)
            log.info("user %s gave the access key", user.id)
            await self._say(ev.chat_id, MSG_KEY_ACCEPTED)
        elif first_contact or not ev.text or ev.text.startswith("/"):
            await self._say(ev.chat_id, MSG_LOGIN)  # not a guess: nothing is counted
        elif user.failed_keys + 1 >= MAX_WRONG_KEYS:
            await self.store.wrong_key(user.id, now + timedelta(minutes=BLOCK_MINUTES))
            log.warning("user %s blocked after %s wrong keys", user.id, MAX_WRONG_KEYS)
            await self._say(ev.chat_id, MSG_BLOCKED)
        else:
            await self.store.wrong_key(user.id, None)
            await self._say(ev.chat_id, MSG_WRONG_KEY)

    async def _name_step(self, ev: Inbound, user: User, key: bool) -> None:
        name = " ".join(ev.text.split())
        valid = (
            not key
            and not ev.attachments
            and NAME_LENGTH[0] <= len(name) <= NAME_LENGTH[1]
            and not name.startswith("/")
            and any(char.isalpha() for char in name)
        )
        if not valid:
            await self._say(ev.chat_id, MSG_NAME_NEEDED)
            return
        active = await self.store.activate_user(user.id, name)
        if active is None:
            await self._say(ev.chat_id, MSG_NAME_TAKEN)
            return
        log.info("user %s is now active", user.id)
        await self._say(ev.chat_id, f"{welcome(name)}\n\n{help_text(self.settings)}")
        await self.announce(active, [Change("Novo usuário cadastrado no nheww.")])

    # --- destructive operations ------------------------------------------------------------------

    async def request(
        self, thread_id: int, user: User, operations: list[dict[str, Any]], until: datetime
    ) -> None:
        """Park the operations the model asked for and ask the person for the key, by `until`
        (the deadline the thread is given)."""
        await self.store.add_authorization(thread_id, user.id, operations, until)
        listed = "\n".join(f"• {op['summary']}" for op in operations)
        await self.tell(
            thread_id,
            user.chat_id,
            f"⚠️ Operação destrutiva solicitada:\n{listed}\n\n{MSG_AUTH_KEY}",
            until=until,
        )

    async def _authorization_step(self, ev: Inbound, user: User, pending: dict, key: bool) -> None:
        thread_id = pending["thread_id"]
        if pending["status"] == "awaiting_key":
            if key:
                # The waiting time counts from nheww's last message: it starts again here.
                until = datetime.now(UTC) + timedelta(minutes=self.settings.thread_minutes)
                if await self.store.advance_authorization(
                    pending["id"], "awaiting_key", "awaiting_confirmation", until
                ):
                    await self.store.wait_on_thread(thread_id, until)
                    await self.tell(thread_id, ev.chat_id, MSG_AUTH_CONFIRM, until=until)
                return
            await self._cancel(ev, pending, MSG_AUTH_WRONG_KEY)
            return
        if key or normalize(ev.text).strip(" .!") not in YES or ev.attachments:
            await self._cancel(ev, pending, MSG_AUTH_CANCELLED)
            return
        if not await self.store.advance_authorization(
            pending["id"], "awaiting_confirmation", "executed"
        ):
            return
        lines, changes = [], []
        for operation in pending["operations"]:
            try:
                change = await execute_destructive(self.store, operation)
            except StoreError as exc:
                log.info("authorized operation could not be executed: %s", exc)
                lines.append(f"❌ Não foi possível executar: {operation['summary']}")
                await self._audit(thread_id, user, operation, False, str(exc))
            else:
                lines.append(f"✅ {change.line}")
                changes.append(change)
                await self._audit(thread_id, user, operation, True, change.line)
        # The result is the last word on the operation: the thread ends with it.
        await self.tell(thread_id, ev.chat_id, "\n".join(lines), last=True)
        if changes:
            await self.announce(user, changes)

    async def _cancel(self, ev: Inbound, pending: dict, message: str) -> None:
        if await self.store.advance_authorization(pending["id"], pending["status"], "cancelled"):
            await self.tell(pending["thread_id"], ev.chat_id, message, last=True)

    async def _audit(
        self, thread_id: int, user: User, operation: dict, ok: bool, result: str
    ) -> None:
        await self.store.audit(
            thread_id, user.id, f"{operation['tool']} (authorized)", operation["args"], ok, result
        )

    # --- helpers ---------------------------------------------------------------------------------

    async def _say(self, chat_id: int, text: str) -> None:
        """Say something that belongs to no thread: the steps of the login, the help."""
        await self.transport.send_text(chat_id, text)

    @staticmethod
    async def _quiet(action: Awaitable[None]) -> None:
        """Removing the key from the chat is best effort: it must never break the login."""
        try:
            await action
        except Exception as exc:
            log.debug("could not delete the key message: %s", exc)
