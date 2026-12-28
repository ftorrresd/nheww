"""Audio as the app sends it, made with Python's own writer of WAV files."""

from __future__ import annotations

import io
import math
import wave
from array import array


def wav(seconds: float = 3, *, rate: int = 16000, channels: int = 1, width: int = 2) -> bytes:
    """A tone. `seconds` tells one from another: the same ones are the same bytes."""
    out = io.BytesIO()
    count = round(seconds * rate) * channels
    tone = array("h", (round(9000 * math.sin(n / 6)) for n in range(400))).tobytes()
    with wave.open(out, "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(width)
        file.setframerate(rate)
        file.writeframes((tone * (count * width // len(tone) + 1))[: count * width])
    return out.getvalue()
