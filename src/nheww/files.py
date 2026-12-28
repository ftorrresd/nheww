"""Where the bytes of a file people sent are read from: the only place that knows."""

from __future__ import annotations

from typing import Protocol


class Files(Protocol):
    async def read(self, file: str) -> bytes:
        """The bytes of a file, by the name its attachment has. Raises when it is not there."""
        ...


class NoFiles:
    """No file can reach nheww yet, so there is none to read (#12 keeps them on the server)."""

    async def read(self, file: str) -> bytes:
        raise FileNotFoundError(file)
