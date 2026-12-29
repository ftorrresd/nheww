"""A stand-in for Google: the approval and the parts of Drive that nheww uses, in memory."""

from __future__ import annotations

import asyncio
import json
import re
from base64 import urlsafe_b64encode
from hashlib import sha256
from itertools import count
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import httpx

SCOPE = "https://www.googleapis.com/auth/drive.file"
CLIENT_ID, CLIENT_SECRET = "client-1.apps.example.com", "client-secret-7c1"
FOLDER = "application/vnd.google-apps.folder"


def error(status: int, reason: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "message": "...", "errors": [{"reason": reason}]}})


class FakeGoogle:
    """`transport` is given to httpx in the place of the network; `serve` answers on a real port,
    for a nheww in another process. Only what the client asks for exists: anything else fails the
    test that asked."""

    def __init__(self) -> None:
        self.transport = httpx.MockTransport(self.answer)
        self.refresh_token = "refresh-1-secret"  # the approval that counts; None: it was withdrawn
        self.files: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.codes: dict[str, dict] = {}
        self.requests: list[tuple[str, str]] = []
        # The next answers, whatever is asked: a response, or an exception for a line that drops.
        self.troubles: list[httpx.Response | Exception] = []
        self.drop_uploads = 0  # how many pieces arrive by half before the line drops
        self.full = False
        self.freed_by_deleting = False  # is there room again once a file was deleted?
        self.page = 1000
        self._ids = count(1)
        self._server: asyncio.Server | None = None

    # --- what the owner sees -------------------------------------------------------------------------

    def approve(self, address: str) -> str:
        """The owner approves in the browser. -> the address the browser ends up at."""
        parts = urlsplit(address)
        asked = dict(parse_qsl(parts.query))
        assert parts.path.endswith("/auth") and asked["client_id"] == CLIENT_ID and asked["scope"] == SCOPE
        assert asked["response_type"] == "code" and asked["access_type"] == "offline" and asked["prompt"] == "consent"
        assert asked["code_challenge_method"] == "S256" and re.fullmatch(r"http://127\.0\.0\.1:\d+/?", asked["redirect_uri"])
        code = f"4/code-{next(self._ids)}"
        self.codes[code] = asked
        return f"{asked['redirect_uri']}?{urlencode({'state': asked['state'], 'code': code, 'scope': SCOPE})}"

    def names(self, folder: str | None = None) -> list[str]:
        return sorted(f["name"] for f in self.files.values() if f["mimeType"] != FOLDER and (folder is None or self.files[f["parents"][0]]["name"] == folder))

    def folders(self) -> list[str]:
        return sorted(f["name"] for f in self.files.values() if f["mimeType"] == FOLDER)

    def named(self, name: str) -> dict:
        [found] = [f for f in self.files.values() if f["name"] == name]
        return found

    def by_hand(self, name: str, folder: str) -> None:
        """The owner puts a file of their own in a folder of nheww's. With `drive.file`, nheww does
        not see it; deleting the folder would delete it all the same."""
        [parent] = [f["id"] for f in self.files.values() if f["name"] == folder]
        self._new({"name": name, "parents": [parent]}, b"mine")
        self.named(name)["by_hand"] = True

    def is_by_hand(self, name: str) -> bool:
        return "by_hand" in self.named(name)

    def sent_before(self, name: str, folder: str, content: bytes = b"age-encryption.org/v1") -> None:
        """A picture or document that a nheww from before #66 sent."""
        [parent] = [f["id"] for f in self.files.values() if f["name"] == folder]
        self._new({"name": name, "parents": [parent]}, content)

    # --- what nheww asks -------------------------------------------------------------------------------

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/google")
        self.requests.append((request.method, path))
        if self.troubles:
            trouble = self.troubles.pop(0)
            if isinstance(trouble, Exception):
                raise trouble
            return trouble
        body = request.content
        if path == "/token":
            return self._token({name: values[0] for name, values in parse_qs(body.decode()).items()})
        if path.startswith("/session/"):
            return self._piece(path.rpartition("/")[2], request, body)
        if self.refresh_token is None or request.headers.get("authorization") != f"Bearer access-for-{self.refresh_token}":
            return error(401, "authError")
        if path == "/upload/drive/v3/files" and request.method == "POST":
            return self._begin(request, json.loads(body))
        if path == "/drive/v3/files":
            return self._list(request) if request.method == "GET" else self._new(json.loads(body), b"")
        found = self.files.get(path.removeprefix("/drive/v3/files/"))
        if found is None or "by_hand" in found:
            return error(404, "notFound")
        if request.method == "DELETE":
            self._delete(found["id"])
            return httpx.Response(204)
        assert request.method == "GET" and request.url.params["alt"] == "media"
        start = int(re.fullmatch(r"bytes=(\d+)-", request.headers.get("range", "bytes=0-"))[1])
        return httpx.Response(206 if start else 200, content=found["content"][start:])

    def _token(self, asked: dict) -> httpx.Response:
        if (asked["client_id"], asked["client_secret"]) != (CLIENT_ID, CLIENT_SECRET):
            return httpx.Response(401, json={"error": "invalid_client"})
        given = {"expires_in": 3599, "token_type": "Bearer", "scope": SCOPE}
        if asked["grant_type"] == "authorization_code":
            approved = self.codes.pop(asked["code"], None)
            challenge = urlsafe_b64encode(sha256(asked["code_verifier"].encode()).digest()).decode().rstrip("=")
            if not approved or approved["code_challenge"] != challenge or approved["redirect_uri"] != asked["redirect_uri"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.refresh_token = self.refresh_token or "refresh-2-secret"
            given["refresh_token"] = self.refresh_token
        elif self.refresh_token is None or asked["refresh_token"] != self.refresh_token:
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json=given | {"access_token": f"access-for-{self.refresh_token}"})

    def _list(self, request: httpx.Request) -> httpx.Response:
        q = request.url.params["q"]
        found = [f for f in self.files.values() if "by_hand" not in f]
        for clause in q.split(" and "):
            if parent := re.fullmatch(r"'(\w+)' in parents", clause):
                found = [f for f in found if parent[1] in f["parents"]]
            elif kind := re.fullmatch(r"mimeType = '(.+)'", clause):
                found = [f for f in found if f["mimeType"] == kind[1]]
            else:
                assert clause == "trashed = false", clause
        start = int(request.url.params.get("pageToken", 0))
        more = {"nextPageToken": str(start + self.page)} if len(found) > start + self.page else {}
        return httpx.Response(200, json={"files": [_shown(f) for f in found[start : start + self.page]], **more})

    def _new(self, meta: dict, content: bytes) -> httpx.Response:
        if self.full and content:
            return error(403, "storageQuotaExceeded")
        number = f"id{next(self._ids)}"
        self.files[number] = {
            "id": number, "name": meta["name"], "mimeType": meta.get("mimeType", "application/octet-stream"),
            "parents": meta.get("parents", ["root"]), "content": content,
        }
        return httpx.Response(200, json=_shown(self.files[number]))

    def _delete(self, number: str) -> None:
        self.full = self.full and not self.freed_by_deleting
        del self.files[number]
        for inside in [f["id"] for f in self.files.values() if number in f["parents"]]:
            self._delete(inside)

    def _begin(self, request: httpx.Request, meta: dict) -> httpx.Response:
        if self.full:
            return error(403, "storageQuotaExceeded")
        session = f"s{next(self._ids)}"
        self.sessions[session] = {"meta": meta, "size": int(request.headers["x-upload-content-length"]), "got": b""}
        root = str(request.url).partition("/upload/")[0]
        return httpx.Response(200, headers={"location": f"{root}/session/{session}"})

    def _piece(self, number: str, request: httpx.Request, body: bytes) -> httpx.Response:
        session = self.sessions.get(number)
        if session is None:
            return error(404, "notFound")
        size = session["size"]
        if "done" in session:
            return session["done"]
        if request.headers["content-range"] != f"bytes */{size}":
            first, last, total = map(int, re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", request.headers["content-range"]).groups())
            assert first == len(session["got"]) and last - first + 1 == len(body) and total == size
            assert last + 1 == size or len(body) % (256 * 1024) == 0
            if self.drop_uploads:
                self.drop_uploads -= 1
                session["got"] += body[: len(body) // 2 // (256 * 1024) * (256 * 1024)]
                raise httpx.WriteError("the line dropped", request=request)
            session["got"] += body
        if len(session["got"]) < size:
            got = {"range": f"bytes=0-{len(session['got']) - 1}"} if session["got"] else {}
            return httpx.Response(308, headers=got)
        session["done"] = self._new(session["meta"], session["got"])
        return session["done"]

    # --- on a real port ----------------------------------------------------------------------------------

    async def serve(self) -> str:
        """-> what NHEWW_GOOGLE_URL has to be."""
        self._server = await asyncio.start_server(self._connection, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}/google"

    async def stop(self) -> None:
        if self._server:
            self._server.close()

    async def _connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
        method, target, _ = head[0].split(" ")
        headers = dict(line.split(": ", 1) for line in head[1:] if line)
        headers = {name.lower(): value for name, value in headers.items()}
        body = await reader.readexactly(int(headers.get("content-length", 0)))
        answer = self.answer(httpx.Request(method, f"http://{headers['host']}{target}", headers=headers, content=body))
        more = "".join(f"{name}: {value}\r\n" for name, value in answer.headers.items() if name != "content-length")
        writer.write(f"HTTP/1.1 {answer.status_code} X\r\n{more}content-length: {len(answer.content)}\r\nconnection: close\r\n\r\n".encode() + answer.content)
        await writer.drain()
        writer.close()


def _shown(file: dict) -> dict:
    more = {} if file["mimeType"] == FOLDER else {"size": str(len(file["content"])), "sha256Checksum": sha256(file["content"]).hexdigest()}
    return {key: value for key, value in file.items() if key != "content"} | more
