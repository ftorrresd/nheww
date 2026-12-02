"""A stand-in for the Telegram Bot API, served over real HTTP on localhost.

It lets the tests run the actual aiogram bot (long polling, handlers, sending) without a
token: updates are queued with `push`, and everything the bot calls is recorded in `calls`.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time

from aiohttp import web

BOT = {"id": 999, "is_bot": True, "first_name": "nheww", "username": "nheww_bot"}
GROUP = {"id": -1001, "type": "supergroup", "title": "Casa"}
ANA = {"id": 111, "is_bot": False, "first_name": "Ana", "username": "ana_s"}
BRUNO = {"id": 222, "is_bot": False, "first_name": "Bruno"}
STRANGER = {"id": 333, "is_bot": False, "first_name": "Zé"}


class FakeTelegram:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.files: dict[str, bytes] = {}
        self.reject_html_with: str | None = None  # text that makes HTML parsing "fail"
        self.base = ""
        self._pending: list[dict] = []
        self._update_ids = itertools.count(1)
        self._message_ids = itertools.count(900)
        self._runner: web.AppRunner | None = None

    # ---- test side -------------------------------------------------------------------------

    def push(self, **update) -> None:
        """Queue an update: push(message={...}) or push(callback_query={...})."""
        self._pending.append({"update_id": next(self._update_ids), **update})

    def message(self, message_id: int, sender: dict = ANA, chat: dict = GROUP, **fields) -> dict:
        return {
            "message_id": message_id, "date": int(time.time()), "chat": chat, "from": sender, **fields,
        }

    def sent(self, method: str = "sendMessage") -> list[dict]:
        return [params for name, params in self.calls if name == method]

    async def until(self, predicate, seconds: float = 5.0) -> None:
        try:
            async with asyncio.timeout(seconds):
                while not predicate():  # noqa: ASYNC110 - polling is fine for a test helper
                    await asyncio.sleep(0.01)
        except TimeoutError:
            names = [name for name, _ in self.calls if name != "getUpdates"]
            raise AssertionError(f"timed out waiting; the bot called: {names}") from None

    # ---- server side -----------------------------------------------------------------------

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        app = web.Application()
        app.router.add_post("/bot{token}/{method}", self._method)
        app.router.add_get("/file/bot{token}/{path:.*}", self._file)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        await web.TCPSite(self._runner, host, port).start()
        self.base = f"http://{host}:{self._runner.addresses[0][1]}"

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()

    async def _file(self, request: web.Request) -> web.Response:
        return web.Response(body=self.files[request.match_info["path"].removeprefix("files/")])

    async def _method(self, request: web.Request) -> web.Response:
        method = request.match_info["method"]
        form = await request.post()
        uploads = {k: v.file.read() for k, v in form.items() if isinstance(v, web.FileField)}
        params = {}
        for key, value in form.items():
            if isinstance(value, web.FileField):
                continue
            if value.startswith("attach://"):  # how the Bot API refers to an uploaded file
                params[key] = uploads[value.removeprefix("attach://")]
            elif value[:1] in ("[", "{"):
                params[key] = json.loads(value)
            else:
                params[key] = value
        self.calls.append((method, params))
        handler = getattr(self, f"_{method}", None)
        if handler is None:
            return web.json_response({"ok": True, "result": True})
        result = await handler(params)
        if isinstance(result, web.Response):
            return result
        return web.json_response({"ok": True, "result": result})

    def _outgoing(self, params: dict, **content) -> dict:
        chat_id = int(params["chat_id"])
        chat = GROUP if chat_id == GROUP["id"] else {"id": chat_id, "type": "private"}
        return {
            "message_id": next(self._message_ids), "date": int(time.time()), "chat": chat,
            "from": BOT, **content,
        }

    async def _getMe(self, _params: dict) -> dict:
        flags = (
            "can_join_groups can_read_all_group_messages supports_guest_queries "
            "supports_inline_queries needs_inline_query_location can_connect_to_business "
            "has_main_web_app has_topics_enabled allows_users_to_create_topics has_topic_sidebar "
            "can_manage_bots supports_join_request_queries"
        )
        return BOT | dict.fromkeys(flags.split(), False)

    async def _getUpdates(self, _params: dict) -> list[dict]:
        for _ in range(30):  # a short "long poll"
            if self._pending:
                batch, self._pending = self._pending, []
                return batch
            await asyncio.sleep(0.01)
        return []

    async def _getChatMember(self, params: dict) -> dict:
        user = {ANA["id"]: ANA, BRUNO["id"]: BRUNO}[int(params["user_id"])]
        return {"status": "member", "user": user}

    async def _sendMessage(self, params: dict):
        if self.reject_html_with and params.get("parse_mode") == "HTML" and self.reject_html_with in params["text"]:
            return web.json_response(
                {"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities: unsupported start tag"},
                status=400,
            )
        return self._outgoing(params, text=params["text"])

    async def _sendPhoto(self, params: dict) -> dict:
        size = {"file_id": "sent-photo", "file_unique_id": "u-sent", "width": 1380, "height": 900}
        return self._outgoing(params, photo=[size], caption=params.get("caption"))

    async def _getFile(self, params: dict) -> dict:
        file_id = params["file_id"]
        return {
            "file_id": file_id, "file_unique_id": f"u-{file_id}",
            "file_size": len(self.files[file_id]), "file_path": f"files/{file_id}",
        }
