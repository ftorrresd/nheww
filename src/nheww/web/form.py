"""A form with files (multipart/form-data), read as it arrives.

Starlette reads one whole before it gives any of it, and puts its files in /tmp, which is 64 MB of memory
in production. Here each part is given while it comes in, so a file goes straight to where files.py
writes it down, and is refused there before the rest is sent.
"""

from __future__ import annotations

from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass

from python_multipart.exceptions import FormParserError
from python_multipart.multipart import MultipartParser, parse_options_header


class NoForm(Exception):
    """It is no form, or not a whole one."""


@dataclass(frozen=True)
class Part:
    name: str
    filename: str | None
    content: AsyncIterator[bytes]  # what is not read of it is skipped


class _Reader:
    """What the parser found, in order: the headers of a part (a dict), pieces of it, and its end (None)."""

    def __init__(self, stream: AsyncIterator[bytes], boundary: bytes) -> None:
        self._stream, self._found = stream, deque[dict[bytes, bytes] | bytes | None]()
        self._headers: dict[bytes, bytes] = {}
        self._field = self._value = b""
        self._ended = False
        self._parser = MultipartParser(
            boundary,
            {
                "on_part_begin": self._begin,
                "on_header_field": self._add_field,
                "on_header_value": self._add_value,
                "on_header_end": self._header,
                "on_headers_finished": lambda: self._found.append(self._headers),
                "on_part_data": lambda data, start, end: self._found.append(data[start:end]),
                "on_part_end": lambda: self._found.append(None),
                "on_end": self._end,
            },
        )

    def _begin(self) -> None:
        self._headers = {}

    def _add_field(self, data: bytes, start: int, end: int) -> None:
        self._field += data[start:end]

    def _add_value(self, data: bytes, start: int, end: int) -> None:
        self._value += data[start:end]

    def _header(self) -> None:
        self._headers[self._field.lower()] = self._value
        self._field = self._value = b""

    def _end(self) -> None:
        self._ended = True

    async def next(self) -> dict[bytes, bytes] | bytes | None:
        """Raises StopAsyncIteration at the end of the form, and NoForm."""
        while not self._found:
            if self._ended:
                raise StopAsyncIteration
            piece = await anext(self._stream, None)
            if piece is None:
                raise NoForm
            try:
                self._parser.write(piece)
            except FormParserError as exc:
                raise NoForm from exc
        return self._found.popleft()

    async def content(self) -> AsyncIterator[bytes]:
        while (piece := await self.next()) is not None:
            assert isinstance(piece, bytes)  # noqa: S101 - headers come only after the end of a part
            yield piece


async def parts(stream: AsyncIterator[bytes], content_type: str) -> AsyncIterator[Part]:
    """Raises NoForm."""
    kind, options = parse_options_header(content_type)
    if kind != b"multipart/form-data" or not options.get(b"boundary"):
        raise NoForm
    try:
        reader = _Reader(stream, options[b"boundary"])
    except FormParserError as exc:
        raise NoForm from exc
    while True:
        try:
            headers = await reader.next()
        except StopAsyncIteration:
            return
        assert isinstance(headers, dict)  # noqa: S101 - the part before was read to its end
        _, said = parse_options_header(headers.get(b"content-disposition"))
        content = reader.content()
        yield Part(_words(said.get(b"name")) or "", _words(said.get(b"filename")), content)
        async for _ in content:
            pass


def _words(sent: bytes | None) -> str | None:
    return sent.decode("utf-8", "replace") if sent else None
