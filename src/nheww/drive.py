"""Google Drive: where the copies go. What a copy is, is in copies.py.

nheww asks for one permission, `drive.file`: it reaches the files it made itself, and does not see
that there are others.

**The approval** is given once, by the owner, in the browser of any computer. Google then sends that
browser to an address of the computer it runs on, where nheww is not. So nobody answers there, and the
owner brings the address back by hand, with what Google wrote in it. That works for a server without
a browser and opens no port. What was written in it serves only the nheww that asked (PKCE).

What nheww keeps of it is the refresh token, in a file of its own that only its user can read: not in
the database, which is in every copy. No message or log of this module has a token, or an address
with one.

**What goes wrong** is a DriveFailed, whose `why` says who can do something about it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import secrets
from base64 import urlsafe_b64encode
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .copies import write_private

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/drive.file"
# Where Google sends the browser. Nobody listens there. Any port will do for a "Desktop app".
RETURN = "http://127.0.0.1:47811"
FOLDER = "application/vnd.google-apps.folder"
PIECE = 4 * 1024 * 1024  # bytes sent at once and held in memory; Google wants multiples of 256 KiB
TRIES = 7  # in a row without getting any further: the pauses between them add up to about 2 minutes
LONGEST_PAUSE = 64.0  # seconds

Why = Literal["withdrawn", "client", "off", "full", "busy", "unreachable", "refused"]
_BUSY = {"rateLimitExceeded", "userRateLimitExceeded", "sharingRateLimitExceeded", "backendError"}
_WHY: dict[str, Why] = {
    "storageQuotaExceeded": "full",
    "accessNotConfigured": "off",
    "SERVICE_DISABLED": "off",
    "authError": "withdrawn",
    "insufficientPermissions": "withdrawn",
}


class DriveFailed(Exception):
    """- withdrawn: there is no approval, or it does not count any more. The owner approves again.
    - client: Google does not know the client in the settings.
    - off: the Drive API is not turned on in the Google project.
    - full: there is no room on Drive.
    - busy, unreachable: it did not get better while nheww tried.
    - refused: anything else."""

    def __init__(self, why: Why, detail: str = "") -> None:
        super().__init__(f"Google Drive: {why}" + (f" ({detail})" if detail else ""))
        self.why = why


@dataclass(frozen=True)
class Google:
    """The client of the owner's Google project, and where Google is (the tests have their own)."""

    client_id: str
    client_secret: str = field(repr=False)
    url: str = ""

    @property
    def approval(self) -> str:
        return f"{self.url or 'https://accounts.google.com/o/oauth2/v2'}/auth"

    @property
    def token(self) -> str:
        return f"{self.url or 'https://oauth2.googleapis.com'}/token"

    @property
    def files(self) -> str:
        return f"{self.url or 'https://www.googleapis.com'}/drive/v3/files"

    @property
    def upload(self) -> str:
        return f"{self.url or 'https://www.googleapis.com'}/upload/drive/v3/files"


class Approval:
    """The refresh token, in its file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def exists(self) -> bool:
        return self.path.is_file()

    def token(self) -> str:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))["refresh_token"]
        except (FileNotFoundError, ValueError, KeyError) as exc:
            raise DriveFailed("withdrawn", "there is no approval") from exc

    def save(self, token: str) -> None:
        write_private(self.path, json.dumps({"refresh_token": token}) + "\n")


@dataclass(frozen=True)
class Asked:
    """An approval that was asked for."""

    address: str  # what the owner opens
    state: str
    verifier: str = field(repr=False)


@dataclass(frozen=True)
class OnDrive:
    id: str
    name: str
    size: int = 0
    gone: str | None = None  # the day since when the casa does not have it any more


class Drive:
    """`moved` is called whenever something got further. `wait` and `transport` are there for the
    tests."""

    def __init__(
        self,
        google: Google,
        approval: Approval,
        *,
        moved: Callable[[], None] = lambda: None,
        wait: Callable[[float], Awaitable[None]] = asyncio.sleep,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.approval = approval
        self._google, self._moved, self._wait = google, moved, wait
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(120, connect=20), transport=transport, trust_env=False
        )
        self._pass: _Secret | None = None  # what Google gives for the approval, for an hour

    async def __aenter__(self) -> Drive:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    # --- the approval ----------------------------------------------------------------------------

    def ask(self) -> Asked:
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = {
            "client_id": self._google.client_id,
            "redirect_uri": RETURN,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",  # or Google gives no refresh token the second time
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return Asked(f"{self._google.approval}?{urlencode(query)}", state, verifier)

    async def approved(self, asked: Asked, address: str) -> None:
        """`address` is where the browser ended up. Raises ValueError with what is wrong with it,
        in words for the owner."""
        said = {
            name: values[0] for name, values in parse_qs(urlsplit(address.strip()).query).items()
        }
        if "error" in said:
            raise ValueError("Google says that the access was not approved.")
        if "code" not in said or "state" not in said:
            raise ValueError(f"That is not the address. It begins with {RETURN}/?")
        if not secrets.compare_digest(said["state"].encode(), asked.state.encode()):
            raise ValueError("That address is of another try. Open the link above, the last one.")
        given = await self._ask_for_token(
            {
                "grant_type": "authorization_code",
                "code": said["code"],
                "code_verifier": asked.verifier,
                "redirect_uri": RETURN,
            }
        )
        if SCOPE not in given.get("scope", "").split():
            raise ValueError("Google gave no access to Drive: leave its box ticked.")
        if "refresh_token" not in given:
            raise ValueError("Google gave an access that does not last. Try again.")
        self.approval.save(given["refresh_token"])
        self._pass = _Secret(given["access_token"])

    async def _ask_for_token(self, what: dict[str, str]) -> dict[str, Any]:
        if not (self._google.client_id and self._google.client_secret):
            raise DriveFailed("client", "not in the settings")
        client = {
            "client_id": self._google.client_id,
            "client_secret": self._google.client_secret,
        }
        answer = await self._patiently("POST", self._google.token, data=client | what)
        if answer.status_code == 200:
            return answer.json()
        said = _json(answer).get("error")
        if said == "invalid_grant":
            raise DriveFailed("withdrawn", "invalid_grant")
        if said in ("invalid_client", "unauthorized_client", "deleted_client"):
            raise DriveFailed("client", said)
        raise _failure(answer)

    # --- files -----------------------------------------------------------------------------------

    async def folders(self) -> list[OnDrive]:
        """Those that nheww made, the oldest first."""
        return await self._list(f"mimeType = '{FOLDER}' and trashed = false")

    async def files(self, folder: str) -> list[OnDrive]:
        return await self._list(f"'{folder}' in parents and trashed = false")

    async def _list(self, query: str) -> list[OnDrive]:
        found: list[OnDrive] = []
        page: dict[str, str] = {}
        while True:
            fields = "nextPageToken,files(id,name,size,appProperties)"
            asked = {"q": query, "fields": fields, "pageSize": "1000", "orderBy": "createdTime"}
            said = (await self._send("GET", self._google.files, params=asked | page)).json()
            found += [
                OnDrive(
                    file["id"],
                    file["name"],
                    int(file.get("size", 0)),
                    file.get("appProperties", {}).get("gone"),
                )
                for file in said.get("files", [])
            ]
            if "nextPageToken" not in said:
                return found
            page = {"pageToken": said["nextPageToken"]}

    async def new_folder(self, name: str) -> str:
        made = await self._send(
            "POST",
            self._google.files,
            params={"fields": "id"},
            json={"name": name, "mimeType": FOLDER},
        )
        return made.json()["id"]

    async def mark(self, file: OnDrive, gone: str | None) -> None:
        """Write on a file since when the casa does not have it. Only nheww sees it."""
        what = {"appProperties": {"gone": gone}}
        await self._send("PATCH", f"{self._google.files}/{file.id}", json=what)

    async def delete(self, number: str) -> None:
        """A file, or a folder with all that is in it. It does not go to the trash."""
        await self._send("DELETE", f"{self._google.files}/{number}", fine=(200, 204, 404))

    async def upload(self, folder: str, path: Path, name: str) -> None:
        """A file appears on Drive only when all of it is there."""
        size = path.stat().st_size
        for _ in range(3):
            begun = await self._send(
                "POST",
                self._google.upload,
                params={"uploadType": "resumable", "fields": "id,sha256Checksum"},
                json={"name": name, "parents": [folder]},
                headers={
                    "x-upload-content-type": "application/octet-stream",
                    "x-upload-content-length": str(size),
                },
            )
            made = await self._send_pieces(begun.headers["location"], path, size)
            if made is None:
                continue  # Google forgot about it: from the beginning
            if made.get("sha256Checksum") not in (None, await asyncio.to_thread(_digest, path)):
                await self.delete(made["id"])
                continue
            return
        raise DriveFailed("refused", "an upload did not arrive whole")

    async def _send_pieces(self, session: str, path: Path, size: int) -> dict[str, Any] | None:
        """After a line that dropped, Google is asked how much of the file it has."""
        at, tries, lost = 0, 0, False
        while True:
            if lost:
                piece, says = b"", f"bytes */{size}"
            else:
                piece = await asyncio.to_thread(_piece, path, at)
                says = f"bytes {at}-{at + len(piece) - 1}/{size}"
            answer: httpx.Response | None = None
            failed = DriveFailed("unreachable")
            try:
                answer = await self._http.put(
                    session, content=piece, headers={"content-range": says}
                )
            except httpx.TransportError as exc:
                failed = DriveFailed("unreachable", type(exc).__name__)
            if answer is not None:
                if answer.status_code in (200, 201):
                    self._moved()
                    return answer.json()
                if answer.status_code == 308:
                    has = re.fullmatch(r"bytes=0-(\d+)", answer.headers.get("range", ""))
                    reached = int(has[1]) + 1 if has else 0
                    lost = False
                    if reached > at:
                        at, tries = reached, 0
                        self._moved()
                        continue
                    at, failed = reached, DriveFailed("busy", "an upload does not get further")
                    if not piece:
                        continue  # it only answered the question
                elif answer.status_code in (404, 410):
                    return None
                else:
                    failed = _failure(answer)
                    if failed.why != "busy":
                        raise failed
            tries, lost = tries + 1, True
            if tries >= TRIES:
                raise failed
            await self._pause(tries, answer)

    async def download(self, file: OnDrive, target: Path) -> None:
        url = f"{self._google.files}/{file.id}"
        tries = 0
        with target.open("wb") as out:
            while True:
                at = out.tell()
                headers = await self._authorization() | ({"range": f"bytes={at}-"} if at else {})
                answer: httpx.Response | None = None
                try:
                    async with self._http.stream(
                        "GET", url, params={"alt": "media"}, headers=headers
                    ) as answer:
                        if answer.status_code == 200 and at:
                            out.seek(0)  # it begins again
                            out.truncate()
                        if answer.status_code in (200, 206):
                            async for piece in answer.aiter_bytes(1024 * 1024):
                                out.write(piece)
                                self._moved()
                            return
                        if answer.status_code == 416:  # there was no more than what is here
                            return
                        await answer.aread()
                    if answer.status_code == 401:
                        self._pass = None
                    failed = _failure(answer)
                    if failed.why != "busy" and not (answer.status_code == 401 and tries == 0):
                        raise failed
                except httpx.TransportError as exc:
                    failed = DriveFailed("unreachable", type(exc).__name__)
                tries = 1 if out.tell() > at else tries + 1
                if tries >= TRIES:
                    raise failed
                await self._pause(tries, answer)

    # --- asking ----------------------------------------------------------------------------------

    async def _send(
        self,
        method: str,
        url: str,
        *,
        fine: tuple[int, ...] = (200,),
        headers: Any = None,
        **what: Any,
    ) -> httpx.Response:
        for again in (False, True):
            passes = await self._authorization()
            answer = await self._patiently(method, url, headers=passes | (headers or {}), **what)
            if answer.status_code in fine:
                return answer
            if answer.status_code == 401 and not again:
                self._pass = None  # it lasts an hour: ask for another
                continue
            break
        raise _failure(answer)

    async def _authorization(self) -> dict[str, str]:
        if self._pass is None:
            token = await asyncio.to_thread(self.approval.token)
            given = await self._ask_for_token(
                {"grant_type": "refresh_token", "refresh_token": token}
            )
            self._pass = _Secret(given["access_token"])
        return {"authorization": f"Bearer {self._pass.value}"}

    async def _patiently(self, method: str, url: str, **what: Any) -> httpx.Response:
        """The first answer that is not about being busy."""
        tries = 0
        while True:
            answer: httpx.Response | None = None
            try:
                answer = await self._http.request(method, url, **what)
                failed = _failure(answer)
                if answer.is_success or failed.why != "busy":
                    self._moved()
                    return answer
            except httpx.TransportError as exc:
                failed = DriveFailed("unreachable", type(exc).__name__)
            tries += 1
            if tries >= TRIES:
                raise failed
            await self._pause(tries, answer)

    async def _pause(self, tries: int, answer: httpx.Response | None) -> None:
        """Twice as long each time, and as long as Google asks for, within reason."""
        asked = answer.headers.get("retry-after", "") if answer is not None else ""
        seconds = min(2.0**tries, LONGEST_PAUSE) + random.random()  # noqa: S311 - it is no secret
        await self._wait(max(seconds, min(float(asked), 300.0) if asked.isdigit() else 0.0))


class _Secret:
    """A text that no log or error shows."""

    def __init__(self, value: str) -> None:
        self.value = value


def _json(answer: httpx.Response) -> dict[str, Any]:
    try:
        said = answer.json()
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def _failure(answer: httpx.Response) -> DriveFailed:
    """What an answer that is not the expected one means. Of what Google wrote, only its code
    goes on."""
    said = _json(answer).get("error")
    reasons: list[str] = []
    if isinstance(said, dict):
        listed = [*(said.get("errors") or []), *(said.get("details") or [])]
        reasons = [
            str(one["reason"]) for one in listed if isinstance(one, dict) and "reason" in one
        ]
    elif isinstance(said, str):
        reasons = [said]
    detail = " ".join(
        [str(answer.status_code), *(r for r in reasons if re.fullmatch(r"\w{1,60}", r))]
    )
    for reason in reasons:
        if reason in _WHY:
            return DriveFailed(_WHY[reason], detail)
    if answer.status_code == 429 or answer.status_code >= 500 or _BUSY & set(reasons):
        return DriveFailed("busy", detail)
    return DriveFailed("withdrawn" if answer.status_code == 401 else "refused", detail)


def _piece(path: Path, at: int) -> bytes:
    with path.open("rb") as source:
        source.seek(at)
        return source.read(PIECE)


def _digest(path: Path) -> str:
    with path.open("rb") as source:
        digest = sha256()
        while piece := source.read(1024 * 1024):
            digest.update(piece)
    return digest.hexdigest()
