"""A terminal chat with nheww, for trying the whole system locally without Telegram.

It drives the same engine, database and model as production; only the chat is replaced. Two
pretend household members can talk, send receipt files from disk, reply and tap buttons.
"""

from __future__ import annotations

import asyncio
import hashlib
import shlex
from pathlib import Path

from .engine import Buttons, Engine
from .models import Attachment, Inbound, Sender
from .text import to_plain

CHAT_ID = 1
HELP = """\
Escreva uma mensagem e tecle Enter. Comandos:
  /eu 1|2                  troca quem está falando
  /foto CAMINHO [legenda]  manda uma foto de comprovante (jpg, png, webp)
  /pdf CAMINHO [legenda]   manda um comprovante em PDF
  /audio CAMINHO           manda um áudio (ogg/opus ou wav)
  /r ID texto              responde à mensagem ID
  /b ID N                  toca no botão N da mensagem ID
  /ajuda                   mostra esta ajuda
  /sair                    encerra"""

_KINDS = {"/foto": "image", "/pdf": "pdf", "/audio": "voice"}


class ConsoleTransport:
    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.files: dict[str, Path] = {}
        self.buttons: dict[int, Buttons] = {}
        self._next_id = 100

    def next_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def send_text(
        self,
        chat_id: int,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: Buttons | None = None,
    ) -> int:
        message_id = self.next_id()
        target = f" (em resposta à #{reply_to})" if reply_to else ""
        print(f"\nnheww [#{message_id}]{target}:\n{to_plain(text)}")
        if buttons:
            self.buttons[message_id] = buttons
            print(
                "  " + "   ".join(f"[{i}] {label}" for i, (label, _) in enumerate(buttons, start=1))
            )
        return message_id

    async def send_photo(self, chat_id: int, png: bytes, caption: str) -> int:
        message_id = self.next_id()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / f"grafico-{message_id}.png"
        path.write_bytes(png)
        print(f"\nnheww [#{message_id}] enviou um gráfico: {path}  ({to_plain(caption)})")
        return message_id

    async def send_file(self, chat_id: int, kind: str, file_id: str, caption: str) -> int:
        message_id = self.next_id()
        print(
            f"\nnheww [#{message_id}] reenviou o arquivo {self.files.get(file_id, file_id)}  ({to_plain(caption)})"
        )
        return message_id

    async def edit_text(self, chat_id: int, message_id: int, text: str) -> None:
        self.buttons.pop(message_id, None)
        print(f"\n(mensagem #{message_id} atualizada)\n{to_plain(text)}")

    async def clear_buttons(self, chat_id: int, message_id: int) -> None:
        self.buttons.pop(message_id, None)

    async def typing(self, chat_id: int) -> None:
        return None

    async def download(self, file_id: str) -> bytes:
        return self.files[file_id].read_bytes()

    def register_file(self, path: Path) -> tuple[str, str]:
        """Give a local file the two ids Telegram would: one to fetch it, one to recognise it."""
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        file_id = f"local-{digest}"
        self.files[file_id] = path
        return file_id, digest


async def run_console(engine: Engine, transport: ConsoleTransport, names: list[str]) -> None:
    people = [Sender(i, name, None) for i, name in enumerate(names, start=1)]
    for person in people:  # both are known from the start, as in the real group
        await engine.store.upsert_member(person)
    me = people[0]
    print(f"nheww no terminal. Falando como {me.name}. /ajuda mostra os comandos.")
    while True:
        try:
            line = (await asyncio.to_thread(input, f"\n{me.name}> ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not line:
            continue
        command, _, rest = line.partition(" ")
        event = Inbound(chat_id=CHAT_ID, sender=me, message_id=transport.next_id())
        try:
            if command == "/sair":
                return
            if command == "/ajuda":
                print(HELP)
                continue
            if command == "/eu":
                me = people[int(rest) - 1]
                print(f"Agora falando como {me.name}.")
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
                event.text = text
            elif command == "/b":
                target, _, number = rest.partition(" ")
                _, data = transport.buttons[int(target.lstrip("#"))][int(number) - 1]
                _, question_id, index = data.split(":")
                event.message_id = None
                event.button = (int(question_id), int(index))
            elif command.startswith("/"):
                print("Comando desconhecido. /ajuda mostra os comandos.")
                continue
            else:
                event.text = line
        except (ValueError, IndexError, KeyError, OSError) as exc:
            print(f"Não entendi o comando ({exc}). /ajuda mostra os comandos.")
            continue
        await engine.handle(event)
