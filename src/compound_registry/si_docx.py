"""Supporting information as a Word document (.docx), without any dependency.

A .docx is a zip of XML parts; this module writes the few a valid document
needs: ``[Content_Types].xml``, ``_rels/.rels``, ``word/document.xml``,
``word/styles.xml``, ``word/_rels/document.xml.rels``, ``docProps/core.xml``
and ``docProps/app.xml``.

Page: A4 portrait, 2.5 cm margins; Calibri 11 pt. Per entry: a bold heading
paragraph, the scheme, the procedure paragraphs and the data lines (normal
paragraphs). A run's flags become ``w:b`` / ``w:i`` / ``w:vertAlign``
(superscript or subscript); a compound label is bold.

The scheme is one centred paragraph that holds nothing but
:func:`~compound_registry.si_model.scheme_placeholder` of its compound. The
local Word then replaces it by the embedded ChemDraw object (``si_office``).
When Word or ChemDraw cannot be used (``embed=False``) the paragraph instead
says ``Scheme: schemes/<CORE_STEREO>.cdxml``, so the document still tells
where the drawing is.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from .si_model import Document, Entry, Para, Run, scheme_placeholder

__all__ = ["docx_bytes", "xml_text", "scheme_fallback_text", "FONT", "FONT_SIZE_HALF_POINTS"]

FONT = "Calibri"
FONT_SIZE_HALF_POINTS = 22          # 11 pt
_PAGE = (11906, 16838)              # A4, twentieths of a point
_MARGIN = 1417                      # 2.5 cm
_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _legal(ch: str) -> bool:
    """False for the characters XML 1.0 does not allow (control characters,
    lone surrogates, U+FFFE and U+FFFF)."""
    code = ord(ch)
    return code in (9, 10, 13) or 0x20 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD \
        or code >= 0x10000


def xml_text(text: str) -> str:
    """``text`` ready for element content: illegal characters removed, line
    breaks and tabs turned into spaces, ``& < >`` escaped."""
    text = "".join(ch for ch in text if _legal(ch)).replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return escape(text)


def scheme_fallback_text(core_stereo_id: str) -> str:
    return f"Scheme: schemes/{core_stereo_id}.cdxml"


def _run(run: Run, *, bold: bool = False, size: int | None = None) -> str:
    if not run.text:
        return ""
    props = ""
    if run.bold or run.compound or bold:
        props += "<w:b/>"
    if run.italic:
        props += "<w:i/>"
    if size is not None:
        props += f'<w:sz w:val="{size}"/>'
    if run.sup:
        props += '<w:vertAlign w:val="superscript"/>'
    elif run.sub:
        props += '<w:vertAlign w:val="subscript"/>'
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{xml_text(run.text)}</w:t></w:r>'


def _paragraph(para: Para, *, style: str | None = None, bold: bool = False) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return "<w:p>" + ppr + "".join(_run(run, bold=bold) for run in para) + "</w:p>"


def _scheme_paragraph(text: str) -> str:
    return ('<w:p><w:pPr><w:pStyle w:val="SiScheme"/><w:jc w:val="center"/></w:pPr>'
            f'<w:r><w:t xml:space="preserve">{xml_text(text)}</w:t></w:r></w:p>')


def _entry(entry: Entry, embed: bool) -> list[str]:
    parts = [_paragraph(entry.heading, style="SiHeading", bold=True)]
    if entry.scheme is not None:
        cs = entry.core_stereo_id
        parts.append(_scheme_paragraph(scheme_placeholder(cs) if embed
                                       else scheme_fallback_text(cs)))
    parts.extend(_paragraph(para) for para in entry.procedure)
    parts.extend(_paragraph(line.para) for line in entry.lines)
    return parts


def _document_xml(document: Document, embed: bool) -> str:
    body = ['<w:p><w:pPr><w:pStyle w:val="SiTitle"/></w:pPr><w:r><w:rPr><w:b/></w:rPr>'
            '<w:t>Experimental part</w:t></w:r></w:p>']
    for entry in document.entries:
        body.extend(_entry(entry, embed))
    width, height = _PAGE
    section = (f'<w:sectPr><w:pgSz w:w="{width}" w:h="{height}"/>'
               f'<w:pgMar w:top="{_MARGIN}" w:right="{_MARGIN}" w:bottom="{_MARGIN}" '
               f'w:left="{_MARGIN}" w:header="709" w:footer="709" w:gutter="0"/></w:sectPr>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:document xmlns:w="{_NS_W}"><w:body>' + "".join(body) + section
            + "</w:body></w:document>")


def _styles_xml() -> str:
    font = f'<w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:cs="{FONT}" w:eastAsia="{FONT}"/>'
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<w:styles xmlns:w="{_NS_W}">'
            f'<w:docDefaults><w:rPrDefault><w:rPr>{font}<w:sz w:val="{FONT_SIZE_HALF_POINTS}"/>'
            f'<w:szCs w:val="{FONT_SIZE_HALF_POINTS}"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="259" w:lineRule="auto"/>'
            '</w:pPr></w:pPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
            '<w:qFormat/></w:style>'
            '<w:style w:type="paragraph" w:customStyle="1" w:styleId="SiTitle">'
            '<w:name w:val="SI Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
            '<w:qFormat/><w:pPr><w:keepNext/><w:spacing w:after="240"/></w:pPr>'
            '<w:rPr><w:b/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:customStyle="1" w:styleId="SiHeading">'
            '<w:name w:val="SI Heading"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
            '<w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="360" w:after="120"/></w:pPr>'
            '<w:rPr><w:b/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:customStyle="1" w:styleId="SiScheme">'
            '<w:name w:val="SI Scheme"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
            '<w:pPr><w:keepNext/><w:jc w:val="center"/></w:pPr></w:style>'
            '</w:styles>')


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    '</Types>')

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
    '</Relationships>')

_DOCUMENT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    '</Relationships>')

_APP = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
    '<Application>Microsoft Office Word</Application></Properties>')


def _core(created: datetime) -> str:
    stamp = created.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>Supporting information</dc:title><dc:creator>ChemLinker</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{stamp}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{stamp}</dcterms:modified>'
            '</cp:coreProperties>')


def docx_bytes(document: Document, *, embed: bool = True,
               created: datetime | None = None) -> bytes:
    """The .docx of ``document``. ``embed`` true: each scheme is a paragraph
    holding only its placeholder (for Word to fill); false: a line naming the
    scheme's .cdxml file. ``created`` (default: now) goes in the properties."""
    when = created or datetime.now(timezone.utc)
    parts = [
        ("[Content_Types].xml", _CONTENT_TYPES),
        ("_rels/.rels", _ROOT_RELS),
        ("word/document.xml", _document_xml(document, embed)),
        ("word/styles.xml", _styles_xml()),
        ("word/_rels/document.xml.rels", _DOCUMENT_RELS),
        ("docProps/core.xml", _core(when)),
        ("docProps/app.xml", _APP),
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, text.encode("utf-8"))
    return buffer.getvalue()
