"""Who is asking: logins, passwords, devices, and the limits on guessing a password.

A person's login is their name. It is created, and its password reset, only by the command on
the server (`nheww login`). Logging in gives the browser a long random token of its own, which
it sends with every request; only the token's hash is kept here, as only a slow hash is kept of
a password. A device stays logged in until someone disconnects it, the password is reset, or it
goes unused for DEVICE_DAYS.

The atalho of a person has a code like that token, for the one thing it can do.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import os
import secrets
import sys
import unicodedata
from base64 import b64decode, b64encode
from collections.abc import Awaitable, Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import NamedTuple

from .models import Atalho, Device, User
from .store import Store, name_key

DEVICE_DAYS = 90
PASSWORD_LENGTH = (10, 200)
# How exactly the last use of a device is known. Each update also renews the browser's cookie.
USED_EVERY = timedelta(hours=1)

# scrypt with n=2**15, r=8, p=3: 32 MB and about 0.2 s for each guess (the OWASP cheat sheet's
# setting for this much memory). The server has 2 GB, so passwords are checked one at a time.
WORK = 2**15
_BLOCK, _LANES = 8, 3
# How many logins may wait for that: a second or two in all, which is as long as a person waits
# before pressing again. Whoever comes after them is refused at once, so guesses from any number of
# addresses take one check at a time and nothing more.
LINE = 5
AGAIN_AFTER = timedelta(seconds=5)


class WrongPassword(Exception):
    """The login does not exist or the password is not its own: which one is never told."""


class UnusablePassword(Exception):
    """A new password that is too short or too long."""


class TooManyAttempts(Exception):
    def __init__(self, wait: timedelta) -> None:
        super().__init__(f"refused for {wait}")
        self.wait = wait


class Busy(Exception):
    """There is no room now, whoever is asking: try again in AGAIN_AFTER."""


class NewLogin(NamedTuple):
    person: User
    created: bool  # False: the login existed, and its password was reset
    logged_out: int  # how many devices the reset logged out
    atalho_cancelled: bool  # the reset did it, and there was one


class Seen(NamedTuple):
    device: Device
    renewed: bool  # its last use was just written down: the 90 days start again


# --- guessing ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Limit:
    """After `free` wrong passwords in a row each attempt waits, longer every time; after `most`,
    every attempt is refused until FORGOTTEN has passed since the last wrong one."""

    free: int
    most: int


PER_LOGIN = Limit(free=3, most=10)
PER_ADDRESS = Limit(free=10, most=30)  # a home is one address, with several people behind it
FORGOTTEN = timedelta(minutes=15)
LONGEST_PAUSE = 8.0
REMEMBERED = 10_000  # keys kept at most, so that inventing logins cannot fill the memory


class Attempts:
    """Wrong passwords by key (a login, an address), in memory: a restart forgets them, which
    nobody outside can cause. An attempt counts as wrong from its start, so that many sent at
    the same moment do not all pass for the first."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._wrong: dict[str, tuple[int, datetime]] = {}  # the one that changed last is last

    def _count(self, key: str) -> tuple[int, datetime]:
        count, last = self._wrong.get(key, (0, self._now()))
        return (count, last) if self._now() < last + FORGOTTEN else (0, self._now())

    def begin(self, limits: dict[str, Limit]) -> float:
        """Count one attempt on each key. -> the seconds it has to wait. Raises TooManyAttempts,
        without counting it: insisting does not make the refusal longer."""
        now = self._now()
        counts = {key: self._count(key) for key in limits}
        refused = [
            counts[k][1] + FORGOTTEN - now for k, m in limits.items() if counts[k][0] >= m.most
        ]
        if refused:
            raise TooManyAttempts(max(refused))
        pause = 0.0
        for key, limit in limits.items():
            before = counts[key][0]
            self._wrong.pop(key, None)
            self._wrong[key] = (before + 1, now)
            if before >= limit.free:
                pause = max(pause, min(2.0 ** (before - limit.free), LONGEST_PAUSE))
        while len(self._wrong) > REMEMBERED:
            del self._wrong[next(iter(self._wrong))]
        return pause

    def not_made(self, keys: Collection[str]) -> None:
        """An attempt that was counted, and whose password nobody looked at."""
        for key in keys:
            count, last = self._wrong.get(key, (0, self._now()))
            if count:
                self._wrong[key] = (count - 1, last)

    def right(self, own: str, shared: str | None = None) -> None:
        """The password was right: its own key starts again. On a key others share only this
        attempt is taken back, or one good login would excuse the guesses at another."""
        self._wrong.pop(own, None)
        if shared is not None:
            self.not_made([shared])


def network(address: str) -> str:
    """What counts as one address: an IPv6 customer has at least a whole /64 to choose from."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


# --- hashes --------------------------------------------------------------------------------------


def _scrypt(password: str, salt: bytes, work: int, block: int, lanes: int) -> bytes:
    # The same letters can be typed as different bytes ("ã" as one character or as two).
    data = unicodedata.normalize("NFC", password).encode()
    memory = 128 * block * (work + lanes + 2)  # what OpenSSL counts for it
    return hashlib.scrypt(data, salt=salt, n=work, r=block, p=lanes, maxmem=memory, dklen=32)


def _hash(password: str, work: int) -> str:
    """ "scrypt$32768$8$3$salt$hash": what it takes to check it, so the cost can change."""
    salt = secrets.token_bytes(16)
    key = _scrypt(password, salt, work, _BLOCK, _LANES)
    return f"scrypt${work}${_BLOCK}${_LANES}${b64encode(salt).decode()}${b64encode(key).decode()}"


def _matches(password: str, stored: str) -> bool:
    _, work, block, lanes, salt, key = stored.split("$")
    found = _scrypt(password, b64decode(salt), int(work), int(block), int(lanes))
    return hmac.compare_digest(found, b64decode(key))


def _give_way() -> None:
    """The thread that checks passwords runs when the rest of nheww has nothing to do: otherwise
    guesses would slow down everything else. (Only Linux has a priority for each thread.)"""
    if sys.platform == "linux":
        os.nice(15)


def _token_hash(token: str) -> str:
    """A token is 256 random bits, so there is nothing to guess and a fast hash is enough."""
    return hashlib.sha256(token.encode()).hexdigest()


# --- identity ------------------------------------------------------------------------------------


class Identity:
    """`wait` and `work` (the cost of a password's hash) are there for the tests."""

    def __init__(
        self,
        store: Store,
        *,
        wait: Callable[[float], Awaitable[None]] = asyncio.sleep,
        work: int = WORK,
    ) -> None:
        self.store = store
        self._now, self._wait, self._work = store.db.clock, wait, work
        self._attempts = Attempts(self._now)
        self._hashing = ThreadPoolExecutor(1, "passwords", _give_way)  # one at a time: see WORK
        self._in_line = 0  # logins that are being checked, or wait for it
        self._nobody = _hash(secrets.token_hex(), work)  # checked when the login does not exist

    async def set_login(self, name: str, password: str) -> NewLogin:
        """Create the login, or reset its password and log out all of its devices, and
        cancel its atalho. Raises
        UnusablePassword, and StoreError for a name that cannot be used."""
        hashed = await self._new_hash(password)
        found = await self.store.login(name)
        person = found[0] if found else await self.store.add_person(name)
        atalho = await self.store.atalho_of(person.id)
        logged_out = await self.store.set_password(person.id, hashed, log_out=True)
        return NewLogin(person, not (found and found[1]), logged_out, atalho is not None)

    async def is_password(self, name: str, password: str) -> bool:
        """For the program itself: whoever asks over the web goes through `log_in`."""
        found = await self.store.login(name)
        return bool(found and found[1]) and await self._check(password, found[1])

    async def log_in(
        self, name: str, password: str, *, address: str, device: str, replacing: str | None = None
    ) -> tuple[Device, str]:
        """-> the new device and its token, which is not kept anywhere else. `replacing` is the
        token the browser had until now. Raises WrongPassword, TooManyAttempts and Busy."""
        own = f"login {name_key(name)}"
        shared = f"address {network(address)}"
        if self._in_line > LINE:
            raise Busy  # before it is counted, so that it costs nothing on either side
        await self._wait_turn({own: PER_LOGIN, shared: PER_ADDRESS})
        if self._in_line > LINE:  # by now
            self._attempts.not_made([own, shared])
            raise Busy
        self._in_line += 1
        try:
            person, stored = await self.store.login(name) or (None, None)
            right = await self._check(password, stored or self._nobody)
        finally:
            self._in_line -= 1
        if person is None or stored is None or not right:
            raise WrongPassword
        # Checking took a while: a password that was reset meanwhile lets nobody in.
        if await self.store.login(name) != (person, stored):
            raise WrongPassword
        self._attempts.right(own, shared)
        now, token = self._now(), secrets.token_urlsafe(32)
        await self.store.remove_devices_unused_since(self._oldest())
        if replacing and (old := await self.store.device(_token_hash(replacing))):
            await self.store.remove_device(old.person.id, old.id)
        return await self.store.add_device(person.id, _token_hash(token), device, now), token

    async def seen(self, token: str) -> Seen | None:
        """The device a request comes from; None when it is not logged in (any more)."""
        device = await self.store.device(_token_hash(token))
        if device is None or device.last_used_at <= self._oldest():
            return None
        now = self._now()
        if now - device.last_used_at < USED_EVERY:
            return Seen(device, renewed=False)
        await self.store.device_used(device.id, now)
        return Seen(replace(device, last_used_at=now), renewed=True)

    async def connected(self, device: Device) -> bool:
        """Is a device that was let in before still logged in? For what stays open after its
        request was let in. It does not count as a use: that also renews the browser's cookie,
        which only the start of an answer can do."""
        return any(d.id == device.id for d in await self.devices(device.person))

    async def change_password(self, person: User, current: str, new: str) -> None:
        """Raises WrongPassword, UnusablePassword and TooManyAttempts. The person's devices stay
        logged in: each can be disconnected on its own."""
        _require_usable(new)
        key = f"change {person.id}"  # apart from logging in, which a stranger can use up
        await self._wait_turn({key: PER_LOGIN})
        found = await self.store.login(person.name)
        if not found or not found[1] or not await self._check(current, found[1]):
            raise WrongPassword
        self._attempts.right(key)
        hashed = await self._new_hash(new)
        if await self.store.login(person.name) != found:
            raise WrongPassword  # it was reset meanwhile
        await self.store.set_password(person.id, hashed)

    async def devices(self, person: User) -> list[Device]:
        oldest = self._oldest()
        return [d for d in await self.store.devices(person.id) if d.last_used_at > oldest]

    async def disconnect(self, person: User, device_id: int) -> bool:
        """False when the person has no such device."""
        return await self.store.remove_device(person.id, device_id)

    # An atalho is no device: its code opens one address, which only takes files (web/atalho.py), and it
    # lasts until it is cancelled, replaced, or the password is reset on the server.

    async def make_atalho(self, person: User) -> str:
        """-> its code, which is not kept anywhere else. The one the person had is worth nothing now."""
        code = secrets.token_urlsafe(32)
        await self.store.make_atalho(person.id, _token_hash(code))
        return code

    async def atalho_of(self, person: User) -> Atalho | None:
        return await self.store.atalho_of(person.id)

    async def cancel_atalho(self, person: User) -> bool:
        """False when the person has none."""
        return await self.store.remove_atalho(person.id)

    async def atalho(self, code: str) -> Atalho | None:
        """The atalho a request comes through; None when the code is worth nothing (any more)."""
        found = await self.store.atalho(_token_hash(code))
        if found is not None:
            await self.store.atalho_used(found.id)
        return found

    def _oldest(self) -> datetime:
        return self._now() - timedelta(days=DEVICE_DAYS)

    async def _wait_turn(self, limits: dict[str, Limit]) -> None:
        if pause := self._attempts.begin(limits):
            await self._wait(pause)

    async def _check(self, password: str, stored: str) -> bool:
        return await self._in_turn(_matches, password, stored)

    async def _new_hash(self, password: str) -> str:
        _require_usable(password)
        return await self._in_turn(_hash, password, self._work)

    async def _in_turn[RESULT](self, work: Callable[..., RESULT], *args: object) -> RESULT:
        return await asyncio.get_running_loop().run_in_executor(self._hashing, work, *args)


def _require_usable(password: str) -> None:
    shortest, longest = PASSWORD_LENGTH
    if not shortest <= len(password) <= longest:
        raise UnusablePassword(f"A password has {shortest} to {longest} characters.")
