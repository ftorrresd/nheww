"""Word documents written by hand, so that a test knows all that is in them: DOCX as Word saves them, and ODT as
LibreOffice does. `p` and the like give XML, and `docx` and `odt` the file."""

from __future__ import annotations

import io
import zipfile
from html import escape

OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SPACES = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    f'xmlns:r="{OFFICE}" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
)
PICTURE = '<w:r><w:drawing><a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="rId9"/></pic:blipFill></pic:pic></a:graphicData></a:graphic></w:drawing></w:r>'


def zipped(parts: dict[str, str | bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        for name, data in parts.items():
            made.writestr(name, data)
    return out.getvalue()


def r(text: str) -> str:
    return f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def p(*runs: str, props: str = "") -> str:
    """A paragraph of texts, and of XML where one begins with "<"."""
    return f"<w:p><w:pPr>{props}</w:pPr>{''.join(run if run.startswith('<') else r(run) for run in runs)}</w:p>"


def table(*rows: list[str]) -> str:
    """Of texts, or of the XML of what is in a cell."""
    cells = ["".join(f"<w:tc><w:tcPr/>{cell if cell.startswith('<') else p(cell)}</w:tc>" for cell in row) for row in rows]
    return "<w:tbl><w:tblPr/><w:tblGrid/>" + "".join(f"<w:tr>{row}</w:tr>" for row in cells) + "</w:tbl>"


def docx(*body: str, before: str = "", **parts: str) -> bytes:
    """`parts`: what is in header1, footnotes, settings and the like. The nth is "rId<n>" for the body.
    `before`: what stands before the XML of the document begins."""
    kinds = {name: name.rstrip("0123456789") for name in parts}
    roots = {"header": "hdr", "footer": "ftr"}
    links = "".join(f'<Relationship Id="rId{n}" Type="{OFFICE}/{kinds[name]}" Target="{name}.xml"/>' for n, name in enumerate(parts, start=1))
    links += f'<Relationship Id="rId9" Type="{OFFICE}/image" Target="https://example.com/a.png" TargetMode="External"/>'
    package = "http://schemas.openxmlformats.org/package/2006/relationships"
    return zipped(
        {
            "[Content_Types].xml": "<Types/>",
            "_rels/.rels": f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="word/document.xml"/></Relationships>',
            "word/document.xml": f'<?xml version="1.0"?>{before}<w:document {SPACES}><w:body>{"".join(body)}</w:body></w:document>',
            "word/_rels/document.xml.rels": f'<Relationships xmlns="{package}">{links}</Relationships>',
            **{f"word/{name}.xml": f"<w:{roots.get(kinds[name], kinds[name])} {SPACES}>{xml}</w:{roots.get(kinds[name], kinds[name])}>" for name, xml in parts.items()},
        }
    )


ODF = "urn:oasis:names:tc:opendocument:xmlns"
ODT_SPACES = " ".join(f'xmlns:{name}="{ODF}:{name}:1.0"' for name in ("office", "text", "table", "style")) + f' xmlns:draw="{ODF}:drawing:1.0"'
ODT_PICTURE = '<draw:frame><draw:image/><draw:image/></draw:frame>'


def odt(*body: str, automatic: str = "", masters: str = "", manifest: str = "", before: str = "") -> bytes:
    return zipped(
        {
            "mimetype": "application/vnd.oasis.opendocument.text",
            "META-INF/manifest.xml": f"<manifest>{manifest}</manifest>",
            "content.xml": f'<?xml version="1.0"?>{before}<office:document-content {ODT_SPACES}><office:automatic-styles>{automatic}</office:automatic-styles>'
            f"<office:body><office:text>{''.join(body)}</office:text></office:body></office:document-content>",
            "styles.xml": f"<office:document-styles {ODT_SPACES}><office:master-styles>{masters}</office:master-styles></office:document-styles>",
        }
    )
