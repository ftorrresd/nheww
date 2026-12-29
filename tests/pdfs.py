"""Small PDFs written by hand, so that a test knows every line that is on every page."""

from __future__ import annotations

import io
from collections.abc import Sequence

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject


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


def with_text(picture: Image.Image, lines: Sequence[str], *, covers: float = 1.0, nested: bool = False) -> bytes:
    """A page of A4 with a picture that covers so much of it, from the foot up, and these lines as text.
    `nested`: the picture is in a drawing of its own (a Form XObject), at half its size there."""
    out = PdfWriter(clone_from=io.BytesIO(pdf([lines])))
    page = out.pages[0]
    image = io.BytesIO()
    picture.save(image, "JPEG")
    stream = StreamObject()
    stream.set_data(image.getvalue())
    size = {"/Width": picture.width, "/Height": picture.height, "/BitsPerComponent": 8}
    stream.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image")})
    stream.update({NameObject(name): NumberObject(value) for name, value in size.items()})
    stream.update({NameObject("/ColorSpace"): NameObject("/DeviceGray" if picture.mode == "L" else "/DeviceRGB"), NameObject("/Filter"): NameObject("/DCTDecode")})
    named = DictionaryObject({NameObject("/Pic"): out._add_object(stream)})
    draw = b"q 595 0 0 %.2f 0 0 cm /Pic Do Q\n" % (842 * covers)
    if nested:
        form = StreamObject()
        form.set_data(b"q 297.5 0 0 %.2f 0 0 cm /Pic Do Q" % (421 * covers))
        form.update({
            NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): ArrayObject(map(NumberObject, (0, 0, 298, 421))),
            NameObject("/Resources"): DictionaryObject({NameObject("/XObject"): named}),
        })  # fmt: skip
        named = DictionaryObject({NameObject("/Pic"): out._add_object(form)})
        draw = b"q 2 0 0 2 0 0 cm /Pic Do Q\n"
    page["/Resources"][NameObject("/XObject")] = named
    contents = StreamObject()
    contents.set_data(draw + page.get_contents().get_data())
    page[NameObject("/Contents")] = out._add_object(contents)
    made = io.BytesIO()
    out.write(made)
    return made.getvalue()
