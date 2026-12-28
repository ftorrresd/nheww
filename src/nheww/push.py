"""Web Push, as the standards have it: the server's key (VAPID, RFC 8292), a text that only one
browser can read (RFC 8291), and handing it to the push service that browser named (RFC 8030).

That name comes from a device, so it is not trusted: it could be a way to have the server ask
something of its own network. Only https on the usual port is taken, the name is looked up here and
every address it has must be on the public internet, and the connection goes to the address that
was looked at. An answer is its status: its text is not read, and no redirect is followed.

Nothing in here writes to a log: an address is a secret of its device, like a password.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

LONGEST_ADDRESS = 1000
# Every text is made this long, so that its length says nothing. Push services take at least 4096
# bytes with 103 of encryption, and Mozilla's only 2744 for some phones.
PADDED = 2048
SECONDS = 10.0  # for one delivery, from looking the name up to the answer
# Apple refuses a token that is valid for more than a day, or a new one more than once an hour.
VALID, RENEWED = timedelta(hours=12), timedelta(hours=6)


class Unusable(ValueError):
    """What a device sent is no place to push to."""


class Unreachable(Exception):
    """Nothing was handed over, so trying again cannot make two of it."""


def b64(data: bytes) -> str:
    return urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return urlsafe_b64decode(text + "=" * (-len(text) % 4))


# --- the server's key ----------------------------------------------------------------------------


def new_key() -> str:
    """A private key, as it is kept."""
    number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    return b64(number.to_bytes(32))


def _private(kept: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64(kept)), ec.SECP256R1())


def _point(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


class ServerKey:
    """How push services know nheww. `contact` is the https address they are told to find whoever
    runs it at."""

    def __init__(self, private: str, contact: str) -> None:
        self._key, self._contact = _private(private), contact
        self.public = b64(_point(self._key))
        self._tokens: dict[str, tuple[str, datetime]] = {}  # by push service

    def authorization(self, address: str, now: datetime) -> str:
        parts = urlsplit(address)
        service = f"{parts.scheme}://{parts.netloc}"
        token, made = self._tokens.get(service, ("", now))
        if not token or not now - RENEWED < made <= now:
            token = self._sign({"aud": service, "exp": int((now + VALID).timestamp()), "sub": self._contact})  # fmt: skip
            self._tokens[service] = (token, now)
        return f"vapid t={token}, k={self.public}"

    def _sign(self, claims: Mapping[str, Any]) -> str:
        parts = ({"typ": "JWT", "alg": "ES256"}, claims)
        text = ".".join(b64(json.dumps(part, separators=(",", ":")).encode()) for part in parts)
        r, s = decode_dss_signature(self._key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{text}.{b64(r.to_bytes(32) + s.to_bytes(32))}"


# --- the text ------------------------------------------------------------------------------------


def _derive(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(secret)


def reader(p256dh: str, auth: str) -> tuple[ec.EllipticCurvePublicKey, bytes]:
    """The browser's key and secret. Raises Unusable."""
    try:
        point, secret = unb64(p256dh), unb64(auth)
        if len(point) != 65 or len(secret) != 16:
            raise Unusable
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point), secret
    except ValueError as exc:
        raise Unusable from exc


def encrypt(
    text: bytes,
    p256dh: str,
    auth: str,
    *,
    padded: int = PADDED,
    salt: bytes | None = None,
    own: str | None = None,
) -> bytes:
    """The body of a push. `salt` and `own` (a private key) are new each time; the tests give the
    ones of the standard's example."""
    browser, secret = reader(p256dh, auth)
    salt = salt or os.urandom(16)
    key = _private(own or new_key())
    theirs = browser.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    shared = _derive(
        key.exchange(ec.ECDH(), browser),
        secret,
        b"WebPush: info\0" + theirs + _point(key),
        32,
    )
    cipher = AESGCM(_derive(shared, salt, b"Content-Encoding: aes128gcm\0", 16))
    nonce = _derive(shared, salt, b"Content-Encoding: nonce\0", 12)
    record = (text + b"\x02").ljust(padded + 1, b"\0")
    head = salt + (4096).to_bytes(4) + bytes([65]) + _point(key)
    return head + cipher.encrypt(nonce, record, None)


# --- handing it over -----------------------------------------------------------------------------


def check(address: str) -> None:
    """Raises Unusable for an address that is not one of a push service, as far as it shows."""
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError as exc:
        raise Unusable from exc
    host = parts.hostname or ""
    if (
        len(address) > LONGEST_ADDRESS
        or not address.isascii()
        or not address.isprintable()
        or " " in address
        or "\\" in address
        or parts.scheme != "https"
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
        or parts.fragment
        # A push service has a name: this leaves out every way to write an IP address.
        or not host.rpartition(".")[2].isalpha()
        or "." not in host
    ):
        raise Unusable


# They carry an IPv4 address inside, which could be any.
_WRAPPED = [ipaddress.ip_network(net) for net in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16")]


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return _is_public(str(ip.ipv4_mapped))
        if any(ip in net for net in _WRAPPED):
            return False
    return ip.is_global and not ip.is_multicast


async def look_up(host: str) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM, flags=socket.AI_ADDRCONFIG
    )
    return list(dict.fromkeys(str(address[0]) for *_, address in found))


class _PublicOnly(httpcore.AsyncNetworkBackend):
    def __init__(self, look_up: Callable[[str], Awaitable[list[str]]]) -> None:
        self._look_up = look_up
        self._network = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore's own shape
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            addresses = await self._look_up(host)
        except OSError as exc:
            raise httpcore.ConnectError("unknown name") from exc
        if not addresses or not all(map(_is_public, addresses)):
            raise httpcore.ConnectError("not on the public internet")
        problem: Exception = httpcore.ConnectError()
        for address in addresses[:4]:
            try:
                return await self._network.connect_tcp(address, port, timeout, local_address)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                problem = exc
        raise problem

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class PushServices:
    """The push services out there."""

    def __init__(self, look_up: Callable[[str], Awaitable[list[str]]] = look_up) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(),
            max_connections=8,
            keepalive_expiry=60,
            network_backend=_PublicOnly(look_up),
        )

    async def post(self, address: str, headers: Mapping[str, str], body: bytes) -> int:
        """-> the status of the answer. Raises Unreachable, and TimeoutError or another error when
        nobody can tell whether it arrived."""
        check(address)
        limits = {"connect": 5.0, "write": SECONDS, "read": SECONDS, "pool": SECONDS}
        async with asyncio.timeout(SECONDS):
            try:
                async with self._pool.stream(
                    "POST",
                    address,
                    headers=list(headers.items()),
                    content=body,
                    extensions={"timeout": limits},
                ) as answer:
                    return answer.status
            except (httpcore.ConnectError, httpcore.ConnectTimeout, httpcore.PoolTimeout) as exc:
                raise Unreachable from exc

    async def close(self) -> None:
        await self._pool.aclose()
