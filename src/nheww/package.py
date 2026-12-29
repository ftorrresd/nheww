"""The outside of an office document: a ZIP with XML in it, which is what Word, Excel, LibreOffice and Google write.
word.py and sheets.py say what stands in it. Only used in the process of apart.py.

Nothing outside the file is ever looked for. An XML that declares a type of document (DOCTYPE), which is where
entities come from, is refused: no program writes one here. A part that unpacks into more than `largest` is
stopped while it unpacks, whatever size it claims to have.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from typing import IO, Any
from xml.etree import ElementTree
from xml.parsers import expat

from .formats import NotOpened

LARGEST_PART = 64 * 1024 * 1024  # of XML, unpacked; a contract of a hundred pages has some 5 MB

Element = ElementTree.Element


class _Limited(io.RawIOBase):
    """A part while it is unpacked."""

    def __init__(self, part: IO[bytes], largest: int) -> None:
        self.part = part
        self.left = largest

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        data = self.part.read(min(size, 1 << 16) if size > 0 else 1 << 16)
        self.left -= len(data)
        if self.left < 0:
            raise NotOpened("stopped")
        return data


class Package:
    """Its parts by their names, however the program that made it wrote the bars."""

    def __init__(self, data: bytes, largest: int = LARGEST_PART) -> None:
        self._zip = zipfile.ZipFile(io.BytesIO(data))
        self._names = {self._plain(name): name for name in self._zip.namelist()}
        self._largest = largest

    @staticmethod
    def _plain(name: str) -> str:
        return name.replace("\\", "/").lstrip("/").lower()

    def __contains__(self, name: str) -> bool:
        return self._plain(name) in self._names

    def open(self, name: str) -> _Limited:
        there = self._names[self._plain(name)]
        if self._zip.getinfo(there).flag_bits & 1:
            raise NotOpened("password")
        return _Limited(self._zip.open(there), self._largest)

    def check_password(self) -> None:
        """Of an ODT or an ODS, which says in a part of its own that the others are closed."""
        manifest = "META-INF/manifest.xml"
        if manifest in self:
            with self.open(manifest) as part:
                if b"encryption-data" in b"".join(iter(part.read, b"")):
                    raise NotOpened("password")

    def _check(self, name: str) -> None:
        """A type of document can only be declared before the first element, so no more is looked at."""
        begun = False

        def declared(*_: Any) -> None:
            raise NotOpened("broken")

        def first(*_: Any) -> None:
            nonlocal begun
            begun = True

        parser = expat.ParserCreate()
        parser.StartDoctypeDeclHandler = declared
        parser.StartElementHandler = first
        with self.open(name) as part:
            while not begun and (data := part.read(4096)):
                parser.Parse(data)

    def events(self, name: str, *which: str) -> Iterator[tuple[str, Element]]:
        """The elements of a part as they begin ("start") and as they are complete ("end")."""
        self._check(name)
        with self.open(name) as part:
            try:
                yield from ElementTree.iterparse(part, which)  # noqa: S314 - see _check
            except ElementTree.ParseError as exc:
                if exc.code == 1:  # expat's own "out of memory"
                    raise MemoryError from exc
                raise

    def whole(self, name: str) -> Iterator[Element]:
        """The elements of a small part, each once it is complete. None when there is no such part."""
        if name in self:
            yield from (element for _, element in self.events(name, "end"))

    def tree(self, name: str) -> Element | None:
        """A small part, whole. None: there is no such part."""
        root = None
        for root in self.whole(name):  # noqa: B007 - the last one to be complete holds the others
            pass
        return root

    def children(self, name: str, *path: str) -> Iterator[Element]:
        """What is directly in the element at this path, one after the other, and each forgotten after it:
        a long document is never whole in memory."""
        above: list[Element] = []
        for event, element in self.events(name, "start", "end"):
            if event == "start":
                above.append(element)
                continue
            above.pop()
            if len(above) == len(path) and all(
                tag(one) == wanted for one, wanted in zip(above, path, strict=True)
            ):
                yield element
                above[-1].remove(element)


def tag(element: Element) -> str:
    """Without its namespace: the strict kind of a DOCX or an XLSX has others for the same names."""
    return element.tag.rpartition("}")[2]


def said(element: Element) -> dict[str, str]:
    """Its attributes, without the namespaces."""
    return {name.rpartition("}")[2]: value for name, value in element.attrib.items()}


def get(element: Element, name: str) -> str | None:
    """One of them."""
    for key, value in element.items():
        if key.rpartition("}")[2] == name:
            return value
    return None
