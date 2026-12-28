"""What requests without a login may take from nheww, all together and from each address.

nheww is on the internet, on a small server, so anyone can send it anything, as often as they
like. Whatever comes without the token of a device that is logged in passes here first, and is
refused at once when there is no room for it. A device that is logged in is not counted, so the
people of the casa do not compete with strangers, not even with one behind their own address.

These are nheww's own limits. The proxy's are in Caddyfile, those of the connections in
server/nftables.conf, and those on passwords in identity.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from ..identity import network

# At the same time. The page and its files take a few milliseconds each, so what stays here is
# logins: waiting for their pause (up to 8 s) or for their turn. Each takes some tens of KB.
ROOM = 64

# For each address (an IPv6 network is one). Opening the app for the first time asks for about 15
# things, so twenty new devices behind the address of a casa can do it at the same moment.
AT_ONCE = 300
A_SECOND = 10

REMEMBERED = 10_000  # addresses kept at most, so that many of them cannot fill the memory


class Refused(Exception):
    """There is no room. `status`: 429 when it is this address that asked too much."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class Strangers:
    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._inside = 0
        # What each address has left, and when that was; the one that asked last is last.
        self._left: dict[str, tuple[float, datetime]] = {}

    @contextmanager
    def let_in(self, address: str) -> Iterator[None]:
        """For as long as the request is worked on. Raises Refused."""
        if address in ("127.0.0.1", "::1"):  # health.py: nobody outside has this address
            yield
            return
        self._count(network(address))
        if self._inside >= ROOM:
            raise Refused(503)
        self._inside += 1
        try:
            yield
        finally:
            self._inside -= 1

    def _count(self, address: str) -> None:
        now = self._now()
        left, before = self._left.pop(address, (AT_ONCE, now))
        left = min(AT_ONCE, left + max(0.0, (now - before).total_seconds()) * A_SECOND)
        self._left[address] = (left - 1 if left >= 1 else left, now)
        if len(self._left) > REMEMBERED:
            del self._left[next(iter(self._left))]
        if left < 1:
            raise Refused(429)
