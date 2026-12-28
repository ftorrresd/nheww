"""Audio as the app records it, and the only kind nheww takes: a WAV file of 16-bit samples, one
channel, 16,000 a second. The app writes it itself (web/src/wav.ts), so that whatever a phone or a
computer records there is one format, which is one the transcription service accepts.

Its header has a fixed form of 44 bytes. It is compared, not interpreted, so nothing in a file can
do anything to what reads it, and how long an audio is comes from how many bytes there are.
"""

from __future__ import annotations

import math
import struct

RATE = 16_000
LONGEST = 120  # seconds, what the service takes; the web app stops a little before
HEADER = 44
LARGEST = HEADER + LONGEST * RATE * 2


def seconds(header: bytes, size: int) -> int | None:
    """How long the audio of `size` bytes that begins with `header` is. None: it is not one."""
    data = size - HEADER
    expected = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        *(b"RIFF", size - 8, b"WAVE"),
        *(b"fmt ", 16, 1, 1, RATE, RATE * 2, 2, 16),
        *(b"data", data),
    ) if data > 0 else b""  # fmt: skip
    if data % 2 or not expected or header[:HEADER] != expected:
        return None
    return math.ceil(data / (RATE * 2))
