"""A terminal chat with nheww, for trying the whole system locally without Telegram.

It drives the same engine, gate, database and model as production; only the chat is replaced.
Several pretend people can talk, each in their own private chat with nheww: they log in with
the access key and a name like anyone else, send receipt files from disk, reply and tap buttons.
"""

from __future__ import annotations

import asyncio
import hashlib
import shlex
from pathlib import Path

from .engine import Buttons, Engine
from .models import Attachment, Inbound, Sender
from .text import to_plain

HELP = """\
Escreva uma mensagem e tecle Enter. Comandos:
  /eu N                    troca quem está falando (pessoa 1, 2, ...)
  /foto CAMINHO [legenda]  manda uma foto de comprovante (jpg, png, webp)
  /pdf CAMINHO [legenda]   manda um comprovante em PDF
  /audio CAMINHO           manda um áudio (ogg/opus ou wav)
  /r ID texto              responde à mensagem ID
  /b ID N                  toca no botão N da mensagem ID
  /ajuda                   mostra esta ajuda
  /sair                    encerra
Qualquer outro texto, inclusive /start e /entrar, vai para o nheww."""

_KINDS = {"/foto": "image", "/pdf": "pdf", "/audio": "voice"}


class ConsoleTransport:
    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.files: dict[str, Path] = {}
        self.buttons: dict[int, Buttons] = {}
        # What each message on the screen says, so that /r can quote it as Telegram does.
        self.texts: dict[int, str] = {}
        self._typing: set[int] = set()  # the chats that were told nheww is writing
        self._next_id = 100

    def next_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _sent(self, chat_id: int) -> int:
        """A message is going out to a chat: it gets a number, and nheww is no longer
        "typing" there."""
        self._typing.discard(chat_id)
        return self.next_id()

    @staticmethod
    def _to(chat_id: int) -> str:
        return f"nheww → pessoa {chat_id}"

    async def send_text(
        self,
        chat_id: int,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: Buttons | None = None,
    ) -> int:
        message_id = self._sent(chat_id)
        self.texts[message_id] = to_plain(text)
        target = f" (em resposta à #{reply_to})" if reply_to else ""
        print(f"\n{self._to(chat_id)} [#{message_id}]{target}:\n{to_plain(text)}")
        if buttons:
            self.buttons[message_id] = buttons
            print(
                "  " + "   ".join(f"[{i}] {label}" for i, (label, _) in enumerate(buttons, start=1))
            )
        return message_id

    async def send_photo(self, chat_id: int, png: bytes, caption: str) -> int:
        message_id = self._sent(chat_id)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / f"grafico-{message_id}.png"
        path.write_bytes(png)
        print(f"\n{self._to(chat_id)} [#{message_id}]: gráfico em {path}  ({to_plain(caption)})")
        return message_id

    async def send_file(self, chat_id: int, kind: str, file_id: str, caption: str) -> int:
        message_id = self._sent(chat_id)
        path = self.files.get(file_id, file_id)
        print(f"\n{self._to(chat_id)} [#{message_id}]: arquivo {path}  ({to_plain(caption)})")
        return message_id

    async def edit_text(self, chat_id: int, message_id: int, text: str) -> None:
        self.buttons.pop(message_id, None)
        print(f"\n(mensagem #{message_id} atualizada)\n{to_plain(text)}")

    async def clear_buttons(self, chat_id: int, message_id: int) -> None:
        self.buttons.pop(message_id, None)

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        self.texts.pop(message_id, None)
        print(f"\n(mensagem #{message_id} apagada da conversa: continha a chave de acesso)")

    async def typing(self, chat_id: int) -> None:
        """In Telegram this is the app's own typing indicator, never a message. The terminal
        has no such thing, so here it is one line per answer: printed once, until something is
        sent to that chat."""
        if chat_id not in self._typing:
            self._typing.add(chat_id)
            print(f"\n(nheww está digitando para a pessoa {chat_id}…)")

    async def download(self, file_id: str) -> bytes:
        return self.files[file_id].read_bytes()

    def register_file(self, path: Path) -> tuple[str, str]:
        """Give a local file the two ids Telegram would: one to fetch it, one to recognise it."""
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        file_id = f"local-{digest}"
        self.files[file_id] = path
        return file_id, digest


async def run_console(engine: Engine, transport: ConsoleTransport, people: int) -> None:
    me = 1  # each pretend person is a number: their Telegram id and their private chat's id
    print(
        f"nheww no terminal, com {people} pessoas de teste. Falando como a pessoa {me}. "
        "/ajuda mostra os comandos."
    )
    while True:
        known = await engine.store.get_user(me)
        label = known.name if known and known.name else f"pessoa {me}"
        try:
            line = (await asyncio.to_thread(input, f"\n{label}> ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not line:
            continue
        command, _, rest = line.partition(" ")
        event = Inbound(
            chat_id=me, sender=Sender(me, f"Pessoa {me}", None), message_id=transport.next_id()
        )
        try:
            if command == "/sair":
                return
            if command == "/ajuda":
                print(HELP)
                continue
            if command == "/eu":
                chosen = int(rest)
                if not 1 <= chosen <= people:
                    raise ValueError(f"há {people} pessoas")
                me = chosen
                print(f"Agora falando como a pessoa {me}.")
                continue
            if command in _KINDS:
                parts = shlex.split(rest)
                path = Path(parts[0]).expanduser()
                file_id, unique_id = transport.register_file(path)
                event.attachments = [Attachment(_KINDS[command], file_id, unique_id)]
                event.text = " ".join(parts[1:])
            elif command == "/r":
                target, _, text = rest.partition(" ")
                event.reply_to_message_id = int(target.lstrip("#"))
                event.quoted = transport.texts.get(event.reply_to_message_id)
                event.text = text
            elif command == "/b":
                target, _, number = rest.partition(" ")
                _, data = transport.buttons[int(target.lstrip("#"))][int(number) - 1]
                _, question_id, index = data.split(":")
                event.message_id = None
                event.button = (int(question_id), int(index))
            else:
                event.text = line
        except (ValueError, IndexError, KeyError, OSError) as exc:
            print(f"Não entendi o comando ({exc}). /ajuda mostra os comandos.")
            continue
        if event.message_id is not None and event.text:
            transport.texts[event.message_id] = event.text
        await engine.handle(event)
