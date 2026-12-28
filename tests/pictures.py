"""Invented receipts, drawn here: a paper one of any length, in the formats phones make."""

from __future__ import annotations

import io

import pillow_heif
from PIL import Image, ImageDraw, ImageFont

pillow_heif.register_heif_opener()

GPS, ORIENTATION = 0x8825, 0x0112
MANAUS = {1: "S", 2: (3.0, 6.0, 0.0), 3: "W", 4: (60.0, 1.0, 0.0)}  # the middle of a city: invented

LINES = ["SABOR MINEIRO", "CUPOM FISCAL", "01/12/2026 12:41", "2 PRATO FEITO        58,00", "1 SUCO DE CAJU       12,50", "TOTAL R$ 70,50", "PIX"]


def drawn(width: int = 600, height: int = 800, lines: list[str] | None = None) -> Image.Image:
    """Black print on white paper, from the top to the bottom, with a red mark in the top left
    corner that says which way is up."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    lines = lines or LINES
    step = height / (len(lines) + 1)
    font = ImageFont.load_default(min(width / 18, step * 0.8))
    for number, line in enumerate(lines, start=1):
        draw.text((width * 0.1, step * number - step / 3), line, fill="black", font=font)
    draw.rectangle((0, 0, width // 10, height // 10), fill="red")
    return image


def saved(image: Image.Image, kind: str = "JPEG", *, gps: bool = False, orientation: int = 1) -> bytes:
    """The picture as a file. `orientation`: how the phone was held, as it writes it in Exif; the
    pixels are turned so that the picture is upright for whoever reads that."""
    exif = Image.Exif()
    if gps:
        exif[GPS] = MANAUS
        exif[0x010F] = "Telefone Inventado"
    if orientation != 1:
        exif[ORIENTATION] = orientation
        image = image.transpose({3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_90, 8: Image.Transpose.ROTATE_270}[orientation])
    out = io.BytesIO()
    if kind == "HEIF":
        heif = pillow_heif.from_pillow(image)
        heif.save(out, quality=70, exif=exif.tobytes() if len(exif) else None)
    else:
        image.save(out, kind, **({"exif": exif} if len(exif) else {}))
    return out.getvalue()


def receipt(kind: str = "JPEG", *, width: int = 600, height: int = 800, gps: bool = False, orientation: int = 1, lines: list[str] | None = None) -> bytes:
    return saved(drawn(width, height, lines), kind, gps=gps, orientation=orientation)


def opened(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def upright(image: Image.Image) -> bool:
    """Is the red mark in the top left corner, and nowhere else?"""
    small = image.convert("RGB")
    w, h = small.size

    def red(x: int, y: int) -> bool:
        r, g, b = small.getpixel((x, y))
        return r > 180 and g < 90 and b < 90

    edge = 8
    return red(edge, edge) and not any(red(*at) for at in ((w - edge, edge), (edge, h - edge), (w - edge, h - edge)))
