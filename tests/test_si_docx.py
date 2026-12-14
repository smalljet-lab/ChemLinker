"""Tests for compound_registry.si_docx (the .docx written without a library)."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone

from si_samples import CS1, CS2, entry, heading, sample_document

from compound_registry import si_docx
from compound_registry.si_model import Document, Line, Run, scheme_placeholder

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PARTS = ["[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml",
         "word/_rels/document.xml.rels", "docProps/core.xml", "docProps/app.xml"]


def open_zip(data: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(data))


def paragraphs(data: bytes) -> list[ET.Element]:
    root = ET.fromstring(open_zip(data).read("word/document.xml"))
    return list(root.find(f"{W}body").findall(f"{W}p"))


def text_of(paragraph: ET.Element) -> str:
    return "".join(t.text or "" for t in paragraph.iter(f"{W}t"))


def test_valid_zip_with_every_part_parsing_as_xml():
    data = si_docx.docx_bytes(sample_document())
    archive = open_zip(data)
    assert archive.testzip() is None
    assert archive.namelist() == PARTS                    # content types first
    for name in PARTS:
        ET.fromstring(archive.read(name))
    types = archive.read("[Content_Types].xml").decode("utf-8")
    assert "wordprocessingml.document.main+xml" in types and "styles+xml" in types
    rels = archive.read("_rels/.rels").decode("utf-8")
    assert 'Target="word/document.xml"' in rels
    assert 'Target="styles.xml"' in archive.read("word/_rels/document.xml.rels").decode("utf-8")


def test_page_and_font():
    archive = open_zip(si_docx.docx_bytes(sample_document()))
    root = ET.fromstring(archive.read("word/document.xml"))
    section = root.find(f"{W}body").find(f"{W}sectPr")
    size = section.find(f"{W}pgSz")
    assert (size.get(f"{W}w"), size.get(f"{W}h")) == ("11906", "16838")        # A4 portrait
    margins = section.find(f"{W}pgMar")
    assert {margins.get(f"{W}{side}") for side in ("top", "right", "bottom", "left")} == {"1417"}
    styles = archive.read("word/styles.xml").decode("utf-8")
    assert 'w:ascii="Calibri"' in styles and '<w:sz w:val="22"/>' in styles
    assert 'w:styleId="SiHeading"' in styles and "<w:b/>" in styles


def test_structure_headings_schemes_procedure_and_lines():
    paras = paragraphs(si_docx.docx_bytes(sample_document()))
    texts = [text_of(p) for p in paras]
    assert texts[0] == "Experimental part"
    assert texts[1] == "Acetophenone (S1)"
    assert texts[2] == "Bought from a supplier & used as received."
    assert texts[3] == "Aspect: colourless oil."
    assert texts[4] == "1-Phenylethylamine (S2-rac)"
    assert texts[5] == scheme_placeholder(CS2)
    assert texts[-1].startswith("IR (ATR): " + chr(0x3bd) + "max 2929")
    # one scheme only, in its own centred paragraph holding nothing else
    schemes = [p for p in paras if text_of(p) == scheme_placeholder(CS2)]
    assert len(schemes) == 1 and len(schemes[0].findall(f"{W}r")) == 1
    assert schemes[0].find(f"{W}pPr").find(f"{W}jc").get(f"{W}val") == "center"
    assert sum("[[SCHEME:" in text for text in texts) == 1


def test_heading_runs_are_bold_and_normal_lines_are_not():
    paras = paragraphs(si_docx.docx_bytes(sample_document()))
    heading_para = paras[1]
    assert heading_para.find(f"{W}pPr").find(f"{W}pStyle").get(f"{W}val") == "SiHeading"
    assert all(r.find(f"{W}rPr").find(f"{W}b") is not None for r in heading_para.findall(f"{W}r"))
    body = paras[2]
    assert body.find(f"{W}pPr") is None
    assert body.find(f"{W}r").find(f"{W}rPr") is None


def test_run_styles():
    paras = paragraphs(si_docx.docx_bytes(sample_document()))
    nmr = next(p for p in paras if text_of(p).startswith("1H NMR"))
    runs = nmr.findall(f"{W}r")

    def flags(run):
        props = run.find(f"{W}rPr")
        if props is None:
            return set()
        names = {child.tag[len(W):] for child in props}
        align = props.find(f"{W}vertAlign")
        if align is not None:
            names.add(align.get(f"{W}val"))
        return names

    assert flags(runs[0]) == {"vertAlign", "superscript"}
    assert text_of(runs[0]) == "1"
    assert flags(runs[2]) == {"vertAlign", "subscript"}                  # the 3 of CDCl3
    italic = next(r for r in runs if text_of(r) == chr(0x3b4))
    assert flags(italic) == {"i"}
    first = runs[0].find(f"{W}t")
    assert first.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
    compound = next(r for r in paragraphs(si_docx.docx_bytes(sample_document()))[6].findall(f"{W}r")
                    if text_of(r) == "S1")
    assert flags(compound) == {"b"}


def test_embed_false_names_the_cdxml_instead_of_the_placeholder():
    paras = paragraphs(si_docx.docx_bytes(sample_document(), embed=False))
    texts = [text_of(p) for p in paras]
    assert f"Scheme: schemes/{CS2}.cdxml" in texts
    assert not any("[[SCHEME" in t for t in texts)
    assert sum(t.startswith("Scheme: ") for t in texts) == 1


def test_text_is_escaped_and_illegal_characters_removed():
    nasty = entry(CS1, 1, "S1", heading("A <b> & 'c' \"d\"", CS1, "S1"),
                  procedure=((Run("bell\x07 null\x00 form\x0c ok\ttab\nline  two\ud800 end"),),),
                  lines=(Line("aspect", (Run("</w:t><w:p/>"),)),))
    data = si_docx.docx_bytes(Document(entries=(nasty,)))
    paras = paragraphs(data)                         # parses: nothing broke the markup
    assert text_of(paras[1]) == "A <b> & 'c' \"d\" (S1)"
    assert text_of(paras[2]) == "bell null form ok tab line  two end"
    assert text_of(paras[3]) == "</w:t><w:p/>"
    assert open_zip(data).read("word/document.xml").count(b"<w:p/>") == 0


def test_astral_characters_survive():
    face = chr(0x1F600)
    only = entry(CS1, 1, "S1", heading("x", CS1, "S1"), procedure=((Run("a" + face),),))
    assert text_of(paragraphs(si_docx.docx_bytes(Document(entries=(only,))))[2]) == "a" + face


def test_empty_document_and_created_date():
    when = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    data = si_docx.docx_bytes(Document(entries=()), created=when)
    assert [text_of(p) for p in paragraphs(data)] == ["Experimental part"]
    assert "2026-01-02T03:04:05Z" in open_zip(data).read("docProps/core.xml").decode("utf-8")
    assert si_docx.docx_bytes(Document(entries=()), created=when) == data       # deterministic
