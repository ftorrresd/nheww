"""The outside of files that nheww does not read, enough of each for a program to tell what it is."""

from __future__ import annotations

import io
import zipfile

VIDEO = b"\0\0\0\x20ftypisom\0\0\2\0isomiso2avc1mp41" + b"\0" * 600
MP3 = b"ID3\x04\0\0\0\0\0\x23TSSE" + b"\0\xff\xfb\x90" * 200
OGG = b"OggS\0\2" + b"\0" * 20 + b"\x01\x13OpusHead" + b"\0" * 600
PROGRAM = b"MZ\x90\0\3\0\0\0\4\0\0\0\xff\xff" + b"\0" * 600
RAR = b"Rar!\x1a\x07\x01\0" + b"\x9b" * 600


def packed(**inside: str) -> bytes:
    """A ZIP: two underlines in a name are a bar, and one is a dot."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        for name, text in inside.items():
            made.writestr(name.replace("__", "/").replace("_", "."), text)
    return out.getvalue()


def office(folder: str) -> bytes:
    """`folder`: "word", "xl" or "ppt"."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as made:
        made.writestr("[Content_Types].xml", "<Types/>")
        made.writestr(f"{folder}/document.xml", "<x/>")
    return out.getvalue()


def opendocument(kind: str) -> bytes:
    """`kind`: "text" or "spreadsheet"."""
    return packed(mimetype=f"application/vnd.oasis.opendocument.{kind}", content_xml="<x/>")


def old_office(stream: str) -> bytes:
    """`stream`: "WordDocument", "Workbook", or "EncryptedPackage", which is one of today's with a password."""
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600 + stream.encode("utf-16-le") + b"\0" * 100
