"""Which devices have the conversa on their screen.

An open live feed does not tell: a phone keeps one for a while after its screen goes dark, and so
does a computer with the page behind another. So the app says when the conversa comes on the
screen and when it leaves it, and repeats the first every 20 s (web/src/notifications.tsx). A phone
that loses its network says nothing, and counts as showing it for LEASE more.

It is only in memory: after a restart the devices say it again within those 20 s.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

LEASE = timedelta(seconds=45)
PAGES = 20  # of one device, at most: each tab is one


class Showing:
    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        # By device, until when each of its pages shows it, or did.
        self._until: dict[int, dict[str, datetime]] = {}

    def tell(self, device: int, page: str, showing: bool) -> None:
        pages = self._until.setdefault(device, {})
        if showing or page in pages:
            pages.pop(page, None)  # the one that spoke last is last
            pages[page] = self._now() + (LEASE if showing else timedelta(0))
        while len(pages) > PAGES:
            del pages[next(iter(pages))]

    def has_seen(self, device: int, since: datetime) -> bool:
        """Was the conversa on the device's screen at that moment, or after it?"""
        return any(until > since for until in self._until.get(device, {}).values())
