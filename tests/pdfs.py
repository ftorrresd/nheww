"""Small PDFs written by hand, so that a test knows every line that is on every page."""

from __future__ import annotations

import io
from collections.abc import Sequence

from PIL import Image
from pypdf import PdfWriter


def pdf(pages: Sequence[Sequence[str]]) -> bytes:
    """A PDF with these lines on these pages. A page without lines holds no text at all, which
    is what a scanned page looks like to a program that reads text."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids = []
    for lines in pages:
        shown = b" T* ".join(
            b"(" + line.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b") Tj"
            for line in lines
        )
        stream = b"BT /F1 8 Tf 10 TL 40 800 Td " + shown + b" ET" if lines else b""
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R"
            b" /Resources << /Font << /F1 3 0 R >> >> >>" % len(objects)
        )
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))

    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)


def scanned(*pages: Image.Image | Sequence[str]) -> bytes:
    """A PDF as a scanner or a scanning app makes it: a page for each picture, with nothing on it but
    that. Lines instead of a picture are a page with text, as in `pdf`."""
    whole = PdfWriter()
    for page in pages:
        out = io.BytesIO()
        if isinstance(page, Image.Image):
            page.save(out, "PDF", resolution=100)
        else:
            out.write(pdf([page]))
        whole.append(out)
    out = io.BytesIO()
    whole.write(out)
    return out.getvalue()
