"""Tests for compound_registry.si_export, ``RegistryService.export_si``, the host
operation ``export_si`` and the CLI ``si export`` / ``si list``. ChemDraw and
Word are replaced by a fake with the functions of ``si_office``."""

from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from si_samples import CS1, CS2, sample_document

from compound_registry import cli, host, protocol, si_export, si_office
from compound_registry.cli import main
from compound_registry.host import HomeChoice
from compound_registry.service import RegistryService

MOMENT = datetime(2026, 12, 14, 9, 8, 7)


class FakeOffice:
    """The five functions of si_office; writes what the real programs would."""

    def __init__(self, chemdraw=True, word=True, embed_saved=True, embed_raises=False):
        self.chemdraw, self.word = chemdraw, word
        self.embed_saved, self.embed_raises = embed_saved, embed_raises
        self.rendered_calls: list[list[str]] = []
        self.embed_calls: list[tuple[str, list[tuple[str, str]], str]] = []
        self.temporary_seen: list[bytes] = []

    def chemdraw_available(self):
        return self.chemdraw

    def word_available(self):
        return self.word

    needs_render = staticmethod(si_office.needs_render)

    def render_pdfs(self, pairs):
        self.rendered_calls.append([cdxml.name for cdxml, _pdf in pairs])
        result = si_office.RenderResult(available=self.chemdraw)
        if not self.chemdraw:
            result.warnings.append("ChemDraw was not found on this PC: the scheme PDFs were "
                                   "not made.")
            return result
        for _cdxml, pdf in pairs:
            pdf.write_bytes(b"%PDF-fake")
            result.rendered.append(pdf)
        return result

    def embed_schemes(self, docx_path, placeholders, out_path, *, fallback=None):
        self.embed_calls.append((docx_path.name, [(t, p.name) for t, p in placeholders],
                                 out_path.name))
        self.temporary_seen.append(Path(docx_path).read_bytes())
        if self.embed_raises:
            raise RuntimeError("COM exploded")
        result = si_office.EmbedResult(available=True)
        if self.embed_saved:
            out_path.write_bytes(Path(docx_path).read_bytes() + b"")
            result.saved, result.embedded = True, len(placeholders)
        else:
            result.warnings.append("Word failed (save): locked")
        return result


def run_export(tmp_path, fmt="both", office=None, **kwargs):
    folder = tmp_path / "SI"
    office = office if office is not None else FakeOffice()
    return si_export.export(sample_document(), folder, fmt, office=office, clock=lambda: MOMENT,
                            **kwargs), folder, office


def kinds(result):
    return [f["kind"] for f in result["files"]]


def docx_text(path: Path) -> str:
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")


def test_export_both(tmp_path):
    result, folder, office = run_export(tmp_path)
    assert result["folder"] == str(folder)
    assert result["entries"] == 2 and result["incomplete"] == 1
    assert result["schemes"] == {"written": 1, "kept": 0, "rendered": 1}
    assert result["office"] == {"chemdraw": True, "word": True}
    assert result["opened"] is False and result["warnings"] == []
    assert kinds(result) == ["docx", "tex", "labels", "scheme", "pdf"]
    assert {f["kind"]: f["path"] for f in result["files"]} == {
        "docx": str(folder / "si.docx"), "tex": str(folder / "si.tex"),
        "labels": str(folder / "labels.tex"), "scheme": str(folder / "schemes" / f"{CS2}.cdxml"),
        "pdf": str(folder / "schemes" / f"{CS2}.pdf")}
    assert set(protocol.SI_FILE_KINDS) >= set(kinds(result))
    assert (folder / "schemes" / "manifest.json").is_file()
    assert r"\scheme{schemes/" + CS2 + ".pdf}" in (folder / "si.tex").read_text(encoding="utf-8")
    assert "[[SCHEME:" in docx_text(folder / "si.docx")        # the fake Word copied the input
    assert office.embed_calls == [(office.embed_calls[0][0], [(f"[[SCHEME:{CS2}]]", f"{CS2}.cdxml")],
                                   "si.docx")]
    assert not [p for p in folder.iterdir() if p.name.startswith(".si_embed")]   # temp removed
    assert b"\r" not in (folder / "si.tex").read_bytes()


def test_second_export_keeps_edits_and_renders_only_stale_pdfs(tmp_path):
    first, folder, office = run_export(tmp_path)
    again, _folder, office2 = run_export(tmp_path, office=FakeOffice())
    assert again["schemes"] == {"written": 1, "kept": 0, "rendered": 0}
    assert office2.rendered_calls == [[]]
    cdxml = folder / "schemes" / f"{CS2}.cdxml"
    cdxml.write_text("<CDXML><!-- edited in ChemDraw --></CDXML>", encoding="utf-8")
    os.utime(cdxml, (4_000_000_000, 4_000_000_000))                  # newer than the PDF
    third, _folder, office3 = run_export(tmp_path, office=FakeOffice())
    assert third["schemes"] == {"written": 0, "kept": 1, "rendered": 1}
    assert office3.rendered_calls == [[f"{CS2}.cdxml"]]
    assert "edited in ChemDraw" in cdxml.read_text(encoding="utf-8")
    assert office3.embed_calls[0][1] == [(f"[[SCHEME:{CS2}]]", f"{CS2}.cdxml")]   # kept file embedded


def test_latex_only_and_docx_only(tmp_path):
    result, folder, office = run_export(tmp_path / "a", "latex")
    assert kinds(result) == ["tex", "labels", "scheme", "pdf"] and office.embed_calls == []
    assert not (folder / "si.docx").exists()
    result, folder, office = run_export(tmp_path / "b", "docx")
    assert kinds(result) == ["docx", "scheme"] and office.rendered_calls == []
    assert result["schemes"]["rendered"] == 0
    assert not (folder / "si.tex").exists() and not (folder / "labels.tex").exists()


def test_without_chemdraw_and_word_everything_degrades_with_warnings(tmp_path):
    office = FakeOffice(chemdraw=False, word=False)
    result, folder, _office = run_export(tmp_path, office=office)
    assert result["office"] == {"chemdraw": False, "word": False}
    assert result["schemes"]["rendered"] == 0
    text = "\n".join(result["warnings"])
    assert "scheme PDFs were not made" in text and "Word or ChemDraw cannot be used" in text
    assert "[[SCHEME:" not in docx_text(folder / "si.docx")
    assert f"Scheme: schemes/{CS2}.cdxml" in docx_text(folder / "si.docx")
    tex = (folder / "si.tex").read_text(encoding="utf-8")
    assert "% scheme of ABC0002_01: no PDF" in tex and (folder / "schemes" / f"{CS2}.cdxml").is_file()
    assert office.embed_calls == [] and "pdf" not in kinds(result)


def test_word_without_chemdraw_is_not_used(tmp_path):
    result, folder, office = run_export(tmp_path, "docx", office=FakeOffice(chemdraw=False))
    assert office.embed_calls == [] and result["office"]["chemdraw"] is False
    assert f"Scheme: schemes/{CS2}.cdxml" in docx_text(folder / "si.docx")


def test_locked_docx_is_written_under_a_time_stamped_name(tmp_path, monkeypatch):
    folder = tmp_path / "SI"
    folder.mkdir()
    (folder / "si.docx").write_bytes(b"open in Word")
    monkeypatch.setattr(si_export, "_is_locked", lambda path: path.name == "si.docx")
    result, _folder, office = run_export(tmp_path)
    target = folder / "si_2026-12-14_090807.docx"
    assert target.is_file() and (folder / "si.docx").read_bytes() == b"open in Word"
    assert {"kind": "docx", "path": str(target)} in result["files"]
    assert any("si.docx is open in Word" in w and target.name in w for w in result["warnings"])
    assert office.embed_calls[0][2] == target.name


def test_is_locked(tmp_path):
    path = tmp_path / "x.docx"
    assert si_export._is_locked(path) is False
    path.write_bytes(b"x")
    assert si_export._is_locked(path) is False
    if os.name == "nt":
        with open(path, "rb"):               # a normal reader does not lock it
            assert si_export._is_locked(path) is False


def test_embedding_that_fails_leaves_a_complete_document(tmp_path):
    result, folder, _office = run_export(tmp_path, "docx", office=FakeOffice(embed_saved=False))
    assert f"Scheme: schemes/{CS2}.cdxml" in docx_text(folder / "si.docx")
    assert "Word failed (save): locked" in result["warnings"]
    assert any("written as lines naming their .cdxml" in w for w in result["warnings"])
    assert not [p for p in folder.iterdir() if p.name.startswith(".si_embed")]


def test_a_crashing_office_never_raises(tmp_path):
    result, folder, _office = run_export(tmp_path, office=FakeOffice(embed_raises=True))
    assert any("Word could not embed the schemes: COM exploded" in w for w in result["warnings"])
    assert (folder / "si.docx").is_file() and (folder / "si.tex").is_file()

    class Broken(FakeOffice):
        def render_pdfs(self, pairs):
            raise RuntimeError("ChemDraw exploded")

    result, folder, _office = run_export(tmp_path / "b", "latex", office=Broken())
    assert any("scheme PDFs could not be made: ChemDraw exploded" in w for w in result["warnings"])
    assert (folder / "si.tex").is_file()


def test_unusable_folder_is_a_warning(tmp_path):
    (tmp_path / "SI").write_text("a file", encoding="utf-8")
    result = si_export.export(sample_document(), tmp_path / "SI", "both", office=FakeOffice())
    assert result["files"] == [] and "nothing was written" in result["warnings"][0]


def test_unwritable_si_files_are_warnings(tmp_path, monkeypatch):
    real_open = open

    def refuse(path, *args, **kwargs):
        if str(path).endswith(".tex"):
            raise PermissionError(13, "Permission denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", refuse)
    result, _folder, _office = run_export(tmp_path, "latex")
    assert "tex" not in kinds(result) and "labels" not in kinds(result)
    assert any("si.tex could not be written (Permission denied)" in w for w in result["warnings"])


def test_a_scheme_that_cannot_be_drawn_is_skipped(tmp_path, monkeypatch):
    def broken(entry):
        raise ValueError("bad molecule")

    monkeypatch.setattr(si_export.si_scheme, "scheme_cdxml", broken)
    result, folder, _office = run_export(tmp_path, "latex")
    assert any("The scheme of S2-rac could not be drawn: bad molecule" in w
               for w in result["warnings"])
    assert (folder / "si.tex").is_file() and result["schemes"]["written"] == 0


def test_document_warnings_are_passed_on(tmp_path):
    from compound_registry.si_model import Document

    document = sample_document()
    document = Document(entries=document.entries, labels=document.labels,
                        warnings=("Two entries have the label S1.",))
    result = si_export.export(document, tmp_path / "SI", "latex", office=FakeOffice())
    assert result["warnings"] == ["Two entries have the label S1."]


def test_open_folder(tmp_path):
    asked = []

    def opener(path):
        asked.append(path)
        return True, None

    result, folder, _office = run_export(tmp_path, open_folder=True, opener=opener)
    assert result["opened"] is True and asked == [str(folder)]
    result, _folder, _office = run_export(tmp_path / "x", open_folder=True,
                                          opener=lambda path: (False, "Opening is switched off."))
    assert result["opened"] is False and "Opening is switched off." in result["warnings"]
    result, _folder, _office = run_export(tmp_path / "y", open_folder=True)
    assert result["opened"] is False and "nothing to open it with" in result["warnings"][0]


def test_unknown_format():
    with pytest.raises(ValueError):
        si_export.export(sample_document(), Path("x"), "pdf", office=FakeOffice())


def test_without_the_fake_the_real_office_is_switched_off_in_tests(tmp_path):
    result = si_export.export(sample_document(), tmp_path / "SI", "both", clock=lambda: MOMENT)
    assert result["office"] == {"chemdraw": False, "word": False}
    assert (tmp_path / "SI" / "si.docx").is_file() and (tmp_path / "SI" / "si.tex").is_file()
    assert f"Scheme: schemes/{CS2}.cdxml" in docx_text(tmp_path / "SI" / "si.docx")


# --------------------------------------------------------------------------- service, host, CLI

@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("COMPOUND_REGISTRY_HOME", str(tmp_path / "env-home"))
    for var in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cli, "_is_interactive", lambda: False)


@pytest.fixture
def registry(tmp_path, monkeypatch) -> Path:
    """An empty registry whose SI document is the hand-made sample and whose
    ChemDraw / Word are fakes."""
    home = tmp_path / "home"
    assert main(["--home", str(home), "init"]) == 0
    monkeypatch.setattr(RegistryService, "_si_document", lambda self: sample_document())
    fake = FakeOffice()
    monkeypatch.setattr(RegistryService, "_si_office", staticmethod(lambda: fake))
    return home


def test_service_export_si(registry):
    with RegistryService.open(registry) as svc:
        result = svc.export_si("both")
        assert result["folder"] == str(registry / "SI") == str(svc._si_folder())
        assert (registry / "SI" / "si.tex").is_file() and (registry / "SI" / "si.docx").is_file()
        assert result["opened"] is False
        with pytest.raises(Exception) as caught:
            svc.export_si("pdf")
        assert getattr(caught.value, "code", None) == "invalid_argument"
        opened = []
        svc.opener = lambda path: opened.append(path)
        os.environ.pop("COMPOUND_REGISTRY_NO_OPEN")
        try:
            result = svc.export_si("latex", open=True)
        finally:
            os.environ["COMPOUND_REGISTRY_NO_OPEN"] = "1"
        assert result["opened"] is True and opened == [str(registry / "SI")]


def ask(home, op, params):
    body = json.dumps({"id": "q1", "v": 1, "op": op, "params": params}).encode("utf-8")
    return host.handle_message(body, HomeChoice(home, "host-config")).response


def test_host_export_si(registry):
    answer = ask(registry, "export_si", {"format": "latex"})
    assert answer["ok"] is True
    assert answer["result"]["entries"] == 2 and answer["result"]["schemes"]["rendered"] == 1
    assert answer["result"]["folder"] == str(registry / "SI")
    for bad in ({}, {"format": "pdf"}, {"format": "both", "open": "yes"},
                {"format": "both", "other": 1}):
        assert ask(registry, "export_si", bad)["error"]["code"] == "bad_request"


def test_cli_si_export(registry, capsys):
    base = ["--home", str(registry)]
    assert main(base + ["si", "export", "--format", "both"]) == 0
    text = capsys.readouterr().out
    assert "Supporting information: 2 entries (1 with something missing)." in text
    assert f"Folder: {registry / 'SI'}" in text and "si.docx" in text and "si.tex" in text
    assert "Schemes: 1 written, 0 kept (edited by you), 1 PDF(s) made." in text
    assert "ChemDraw: used, Word: used." in text
    assert main(base + ["si", "export"]) == 0                       # default: both
    assert "0 PDF(s) made." in capsys.readouterr().out
    assert main(base + ["--json", "si", "export", "--format", "latex"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["entries"] == 2 and "docx" not in [f["kind"] for f in document["files"]]
    assert main(base + ["si", "export", "--format", "word"]) == 2


def test_cli_si_list(registry, capsys):
    base = ["--home", str(registry)]
    assert main(base + ["si", "list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split()[:3] == ["1", "S1", CS1] and "missing: Yield" in lines[0]
    assert lines[1].split()[:3] == ["2", "S2-rac", CS2] and lines[1].rstrip().endswith("missing: -")
    assert f"Folder: {registry / 'SI'}" in lines[2]
    assert main(base + ["--json", "si", "list"]) == 0
    assert [e["core_stereo_id"] for e in json.loads(capsys.readouterr().out)["entries"]] \
        == [CS1, CS2]


def test_cli_si_needs_a_subcommand(registry, capsys):
    assert main(["--home", str(registry), "si"]) == 2
